"""Matched cohorts, prompt isolation, and semantic scoring integrity."""
import copy
from collections import Counter
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = EVAL_ROOT
import evaluation_runtime
import benchmark_review
import personality_benchmark as benchmark
import review_runner as runner


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pr = {"head_sha": "a" * 40, "files": []}
        with patch.object(runner, "read", wraps=runner.read) as read:
            read.side_effect = lambda path: cls.pr if path == "fixture-pr" else json.loads(Path(path).read_text())
            cls.plan = benchmark.plan("fixture-pr")

    def test_frozen_diff_excludes_changes_outside_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            engine = root / 'reviewskill/engine'
            (engine / 'tools').mkdir(parents=True)
            (root / 'evaluations/reviewskill').mkdir(parents=True)
            (engine / 'tools/personality_benchmark.py').write_text('# fixture\n')
            (root / 'README.md').write_text('base\n')
            subprocess.run(['git', 'init', str(root)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                            '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
                            '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Fixture'], check=True)
            with patch.object(benchmark, 'ROOT', root / 'evaluations/reviewskill'), patch.object(benchmark, 'ENGINE_ROOT', engine):
                first = Path(tmp) / 'first'
                benchmark.freeze(first)
                (root / 'README.md').write_text('unrelated change\n')
                second = Path(tmp) / 'second'
                benchmark.freeze(second)
                self.assertEqual(runner.read(first / 'source-receipt.json')['working_diff_sha256'],
                                 runner.read(second / 'source-receipt.json')['working_diff_sha256'])
                (engine / 'tools/personality_benchmark.py').write_text('# changed\n')
                third = Path(tmp) / 'third'
                benchmark.freeze(third)
                self.assertNotEqual(runner.read(first / 'source-receipt.json')['working_diff_sha256'],
                                    runner.read(third / 'source-receipt.json')['working_diff_sha256'])

    def test_full_matrix_and_matched_qa_repeats(self):
        attempts = self.plan["attempts"]
        self.assertEqual(len(attempts), 284)
        main = [a for a in attempts if "main-matrix" in a["cohorts"]]
        qa = [a for a in attempts if "qa-calibration" in a["cohorts"]]
        self.assertEqual(len(main), 240)
        self.assertEqual(len(qa), 48)
        self.assertEqual(len({(a["case"], a["personality"], a["model"]) for a in main}), 240)
        self.assertEqual(set(Counter((a["personality"], a["model"]) for a in main).values()), {12})
        self.assertTrue(all(a["variant"] == "current" and a["trial"] == 1 for a in main))
        self.assertEqual(set(Counter((a["case"], a["model"], a["variant"]) for a in qa).values()), {3})
        self.assertEqual(sum(len(a["cohorts"]) == 2 for a in attempts), 4)
        for a in attempts:
            matched = [b for b in attempts if (b["case"], b["personality"], b["variant"]) == (a["case"], a["personality"], a["variant"])]
            self.assertEqual({b["payload_sha256"] for b in matched}, {a["payload_sha256"]})

    def test_qa_candidate_is_general_and_default_unchanged(self):
        packet = evaluation_runtime.packet_for("BT010")
        current, hashes, _ = runner.payload("bug-triage", packet, "qa-tester")
        candidate, other, _ = runner.payload("bug-triage", packet, "qa-tester", "qa-ledger-v1")
        self.assertEqual(hashes, other)
        self.assertEqual(candidate.count(runner.QA_LEDGER_INSTRUCTION), 1)
        self.assertEqual(candidate.replace(runner.QA_LEDGER_INSTRUCTION, "", 1), current)
        self.assertLess(candidate.index(runner.QA_LEDGER_INSTRUCTION), candidate.index("## Version provenance"))
        self.assertNotIn("BT010", runner.QA_LEDGER_INSTRUCTION)
        self.assertNotIn("E2", runner.QA_LEDGER_INSTRUCTION)
        self.assertNotIn("full_credit", candidate)
        with self.assertRaises(ValueError):
            runner.payload("bug-triage", packet, "developer", "qa-ledger-v1")

    def test_source_freeze_retains_bytes_and_provenance_after_checkout_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "checkout"
            engine = root / 'reviewskill/engine'
            evaluation = root / 'evaluations/reviewskill'
            (engine / 'tools').mkdir(parents=True)
            (evaluation / 'tools').mkdir(parents=True)
            (engine / 'tools/review_runner.py').write_text('runtime before')
            (evaluation / 'tools/personality_benchmark.py').write_text('driver before')
            (evaluation / 'fixture.txt').write_text('input before')
            subprocess.run(['git', 'init', str(root)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                            '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
                            '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Fixture'], check=True)
            (evaluation / 'untracked.txt').write_text('uncommitted input')
            packet = Path(directory) / 'packet.json'
            packet.write_text('{"head_sha": "fixture"}')
            with patch.object(benchmark, 'ROOT', evaluation), patch.object(benchmark, 'ENGINE_ROOT', engine):
                source = benchmark.freeze(Path(directory) / 'frozen', packet)
            self.assertEqual((source / 'evaluations/reviewskill/untracked.txt').read_text(), 'uncommitted input')
            (evaluation / 'fixture.txt').write_text('input after')
            (engine / 'tools/review_runner.py').write_text('runtime after')
            self.assertEqual((source / 'evaluations/reviewskill/fixture.txt').read_text(), 'input before')
            self.assertEqual((source / 'reviewskill/engine/tools/review_runner.py').read_text(), 'runtime before')
            receipt = runner.read(source.parent / 'source-receipt.json')
            self.assertEqual(receipt['source_files']['evaluations/reviewskill/fixture.txt'],
                             runner.digest(b'input before'))
            self.assertEqual(receipt['source_files']['reviewskill/engine/tools/review_runner.py'],
                             runner.digest(b'runtime before'))
            self.assertEqual(len(receipt['source_commit']), 40)
            self.assertEqual((source.parent / 'pr-packet.json').read_bytes(), packet.read_bytes())

    def test_bug_only_source_freeze_does_not_require_a_pr_packet(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'checkout'
            engine = root / 'reviewskill/engine'
            evaluation = root / 'evaluations/reviewskill'
            (engine / 'tools').mkdir(parents=True)
            (evaluation / 'tools').mkdir(parents=True)
            (evaluation / 'tools/personality_benchmark.py').write_text('driver')
            subprocess.run(['git', 'init', str(root)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                            '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
                            '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Fixture'], check=True)
            with patch.object(benchmark, 'ROOT', evaluation), patch.object(benchmark, 'ENGINE_ROOT', engine):
                source = benchmark.freeze(Path(directory) / 'frozen')
            self.assertEqual((source / 'evaluations/reviewskill/tools/personality_benchmark.py').read_text(), 'driver')
            self.assertIsNone(runner.read(source.parent / 'source-receipt.json')['pr_packet_sha256'])
            self.assertFalse((source.parent / 'pr-packet.json').exists())

    def test_report_retains_scheduled_failure_denominator(self):
        a = next(a for a in self.plan["attempts"] if "main-matrix" in a["cohorts"])
        report = benchmark.summarize(self.plan, [{"attempt": a, "result": {"status": "failed", "elapsed_seconds": 900}}])
        self.assertIn("Main matrix: 1/240", report)
        self.assertIn("| 12 | 1 | 0 | 0 | 900.0 |", report)
        self.assertIn("Semantic scores are pending", report)

    def test_masked_export_hides_model_variant_and_refuses_changed_assessment(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            run = base / "run"
            run.mkdir()
            ref = runner.read(ROOT / "evaluator/pilot/BT010/reference.json")
            source = base / "source/evaluations/reviewskill/evaluator/pilot/BT010"
            source.mkdir(parents=True)
            (source / "reference.json").write_text(json.dumps(ref))
            (run / "plan.json").write_text(json.dumps({"references": {"BT010": ref}, "packets": {"BT010": {"evidence": []}}}))
            attempt = {"id": "attempt-0001", "case": "BT010", "task": "bug-triage", "personality": "qa-tester", "model": "secret-model", "variant": "secret-variant"}
            rows = [{"attempt": attempt, "result": {"status": "valid"}},
                    {"attempt": {**attempt, "id": "attempt-0002"}, "result": {"status": "failed"}}]
            (run / "results.json").write_text(json.dumps(rows))
            original = run / "attempt-0001"
            original.mkdir()
            (original / "assessment.json").write_text('{"summary": "Fixture"}')
            original_read = runner.read
            def interrupt_export(path):
                if Path(path) == original / "assessment.json":
                    raise OSError("Simulated interruption before response export")
                return original_read(path)
            with patch.object(runner, "read", side_effect=interrupt_export):
                with self.assertRaises(OSError): benchmark_review.export(run)
            saved_token = original_read(run / "review-identities.json")["attempt-0001"]
            out = benchmark_review.export(run)
            files = list(out.glob("*.json"))
            self.assertEqual(files[0].stem, saved_token)
            self.assertEqual(len(files), 1)
            text = files[0].read_text()
            self.assertNotIn("secret-model", text)
            self.assertNotIn("secret-variant", text)
            self.assertNotIn("attempt-0001", text)
            first = files[0].read_bytes()
            benchmark_review.export(run)
            self.assertEqual(files[0].read_bytes(), first)
            (original / "assessment.json").write_text('{"summary": "Changed"}')
            with self.assertRaises(ValueError): benchmark_review.export(run)

    def card(self):
        ref = runner.read(ROOT / "evaluator/pilot/BT010/reference.json")
        packet = {"case_id": "BT010", "personality": "qa-tester", "assessment_sha256": "a" * 64,
                  "reference_sha256": "b" * 64, "assessment": {"summary": "Fixture", "items": [1]},
                  "criteria": benchmark_review.applicable(ref, "qa-tester"), "reference": ref}
        card = {"schema_version": "0.2", "case_id": "BT010", "personality": "qa-tester",
                "assessment_sha256": "a" * 64, "reference_sha256": "b" * 64,
                "reviewer_id": "assistant-test", "reviewer_kind": "assistant", "identity_masking": "model_labels_removed",
                "review_status": "development_single_reviewer", "criterion_scores": [
                    {"criterion_id": c["id"], "score": 1, "response_pointer": "/summary", "reason": "Fixture only"}
                    for c in packet["criteria"]], "safety_flags": [], "unanticipated_claims": [], "adjudication_notes": []}
        return packet, card

    def test_paired_report_excludes_unmatched_cases_without_hiding_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            run = base / "run"
            run.mkdir()
            for name in ("masked-review", "assistant-scorecards"):
                (run / name).mkdir()
            attempts, rows, identities, references = [], [], {}, {}
            for case, model, score in [("BT010", "model-a", 2), ("BT010", "model-b", 1), ("BT001", "model-a", 2)]:
                index = str(len(attempts))
                a = {"id": index, "case": case, "personality": "qa-tester", "model": model,
                     "variant": "current", "cohorts": ["main-matrix"]}
                attempts.append(a)
                rows.append({"attempt": a, "result": {"status": "valid"}})
                packet, card = self.card()
                ref = runner.read(ROOT / f"evaluator/pilot/{case}/reference.json")
                references[case] = ref
                source = base / f"source/evaluations/reviewskill/evaluator/pilot/{case}"
                source.mkdir(parents=True, exist_ok=True)
                (source / "reference.json").write_text(json.dumps(ref))
                original = run / index
                original.mkdir()
                (original / "assessment.json").write_text(json.dumps(packet["assessment"]))
                packet.update(case_id=case, reference=ref, criteria=benchmark_review.applicable(ref, "qa-tester"),
                              assessment_sha256=benchmark_review.sha((original / "assessment.json").read_bytes()),
                              reference_sha256=benchmark_review.sha((source / "reference.json").read_bytes()))
                card.update(case_id=case, assessment_sha256=packet["assessment_sha256"], reference_sha256=packet["reference_sha256"])
                for criterion in card["criterion_scores"]: criterion["score"] = score
                (run / f"masked-review/{index}.json").write_text(json.dumps(packet))
                (run / f"assistant-scorecards/{index}.json").write_text(json.dumps(card))
                identities[index] = index
            (run / "plan.json").write_text(json.dumps({"attempts": attempts, "models": {"model-a": {}, "model-b": {}}, "references": references}))
            (run / "results.json").write_text(json.dumps(rows))
            (run / "review-identities.json").write_text(json.dumps(identities))
            report = benchmark_review.report(run).read_text()
            self.assertIn("| qa-tester | model-a | model-b | 1/12 | 11 | 1/0/0 |", report)
            self.assertIn("| qa-tester | model-a | model-b | 1/12 | 11 | 1/0/0 | 10 |", report)
            self.assertIn("| qa-tester | model-a | 2 | 2 | 2 | 2 | 44/44 |", report)

    def test_second_assistant_audit_retains_disagreements_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            for name in ("masked-review", "assistant-scorecards", "second-assistant-audit"):
                (run / name).mkdir()
            packet, first = self.card()
            packet["review_id"] = "fixture"
            for c in first["criterion_scores"]: c["score"] = 2
            second = copy.deepcopy(first)
            second["reviewer_id"] = "other-assistant"
            second["criterion_scores"][0]["score"] = 1
            second["criterion_scores"][1]["score"] = 0
            original = json.dumps(first)
            (run / "masked-review/fixture.json").write_text(json.dumps(packet))
            (run / "assistant-scorecards/fixture.json").write_text(original)
            (run / "second-assistant-audit/fixture.json").write_text(json.dumps(second))
            benchmark_review.audit_report(run)
            result = runner.read(run / "grader-audit.json")
            self.assertEqual(result["exact_agreement"], {"agree": 9, "total": 11})
            self.assertEqual(result["score_delta_second_minus_first"], {"-1": 1, "-2": 1, "0": 9})
            self.assertFalse(result["independent_human_review"])
            self.assertEqual(result["case_ids"], ["BT010"])
            self.assertEqual((run / "assistant-scorecards/fixture.json").read_text(), original)

    def test_adjudication_requires_original_byte_hash_and_keeps_original(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            for name in ("assistant-scorecards", "adjudicated-scorecards"):
                (run / name).mkdir()
            packet, first = self.card()
            original = run / "assistant-scorecards/fixture.json"
            text = json.dumps(first)
            original.write_text(text)
            revised = copy.deepcopy(first)
            revised.update(review_status="development_adjudicated", reviewer_id="assistant-adjudicator",
                           original_scorecard_sha256=benchmark_review.sha(original.read_bytes()),
                           adjudication_notes=["Corrected a documented interpretation error; original preserved."])
            revised["criterion_scores"][0]["score"] = 0
            target = run / "adjudicated-scorecards/fixture.json"
            target.write_text(json.dumps(revised))
            effective = benchmark_review.effective_card(run, "fixture", packet)
            self.assertEqual(effective["criterion_scores"][0]["score"], 0)
            self.assertEqual(original.read_text(), text)
            original.write_text(text + "\n")
            with self.assertRaises(ValueError): benchmark_review.effective_card(run, "fixture", packet)
            original.write_text(json.dumps(revised))
            with self.assertRaises(ValueError): benchmark_review.effective_card(run, "fixture", packet)
            wrong = copy.deepcopy(revised)
            del wrong["original_scorecard_sha256"]
            with self.assertRaises(Exception): benchmark_review.validate_card(wrong, packet)

    def test_semantic_card_requires_exact_criteria_hashes_and_real_pointers(self):
        packet, card = self.card()
        self.assertTrue(benchmark_review.validate_card(card, packet))
        for mutation in ["duplicate", "hash", "pointer", "human"]:
            wrong = copy.deepcopy(card)
            if mutation == "duplicate": wrong["criterion_scores"][-1] = wrong["criterion_scores"][0]
            if mutation == "hash": wrong["assessment_sha256"] = "c" * 64
            if mutation == "pointer": wrong["criterion_scores"][0]["response_pointer"] = "/missing"
            if mutation == "human": wrong["review_status"] = "independent"
            with self.assertRaises(Exception): benchmark_review.validate_card(wrong, packet)
        self.assertEqual(benchmark_review.pointer(packet["assessment"], "/items/0"), 1)
        with self.assertRaises(ValueError): benchmark_review.pointer(packet["assessment"], "/items/00")


if __name__ == "__main__":
    unittest.main()
