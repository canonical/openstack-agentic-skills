"""Offline format and redaction tests; fixtures are handwritten, not model outputs."""

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = EVAL_ROOT
import evaluation_runtime
from source_excerpts import Redactor, unsafe_markers
import validate_pilot


def read(path):
    source = ROOT / path
    if not source.exists() and path.startswith("schemas/"):
        source = ENGINE_ROOT / path
    return json.loads(source.read_text())


class RedactionTests(unittest.TestCase):
    def test_positional_join_credentials_are_removed(self):
        fake = "eyJz" + "a" * 160 + "=="
        text = f"sunbeam cluster join {fake} --accept-defaults\n"
        result, kinds = Redactor().redact(text)
        self.assertNotIn(fake, result)
        self.assertIn("<OPAQUE_1>", result)
        self.assertIn("OPAQUE", kinds)
        self.assertFalse(unsafe_markers(result))

    def test_hostname_suffix_and_bare_name_correlate(self):
        result, _ = Redactor(["node-a", "node-b"]).redact(
            "node-a.maas node-a node-b.maas node-b\n")
        self.assertEqual(result, "<HOST_1> <HOST_1> <HOST_2> <HOST_2>\n")

    def test_identity_relationships_survive(self):
        source = "198.51.100.1 198.51.100.2 198.51.100.1\n"
        result, _ = Redactor().redact(source)
        self.assertEqual(result, "<IP_1> <IP_2> <IP_1>\n")

    def test_keyed_and_uri_secrets_are_removed(self):
        result, _ = Redactor().redact(
            "password='example-password' token=example-token "
            "mysql://user:example-uri-password@db/service\n")
        for secret in ("example-password", "example-token", "example-uri-password"):
            self.assertNotIn(secret, result)
        self.assertIn("<REDACTED_AUTH>@", result)

    def test_timestamps_errors_and_line_endings_survive(self):
        source = "2026-10-15 10:14:50 host-a.maas\r\nKeyError: empty set\n"
        result, _ = Redactor(["host-a"]).redact(source)
        self.assertEqual(result, "2026-10-15 10:14:50 <HOST_1>\r\nKeyError: empty set\n")

    def test_private_key_marker_is_rejected(self):
        self.assertTrue(unsafe_markers("-----BEGIN PRIVATE KEY-----"))


class FormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validators = {
            name: Draft202012Validator(read(f"schemas/{name}.schema.json"))
            for name in ("case", "reference", "assessment", "scorecard")
        }

    def assessment(self):
        claim = dict(statement="Handwritten fixture only", kind="hypothesis",
                     evidence_ids=["E1"], limitations="No model or live check")
        result = dict(
            schema_version="0.2", case_id="BT001", personality="developer",
            summary="Schema fixture only", classification="insufficient_evidence",
            severity="undetermined", priority="undetermined",
            judgment_rationale=claim, findings=[],
            security=dict(disposition="no_specific_concern", rationale="Fixture", evidence_ids=["E1"]),
            missing_information=[], next_steps=[],
            verification=dict(performed=[], not_performed=["No live checks"]),
            uncertainties=[],
        )
        result.update(copy.deepcopy(read("evaluator/pilot/BT001/reference.json")["expected_outcomes"]))
        return result

    def rejects(self, name, value):
        with self.assertRaises(ValidationError):
            self.validators[name].validate(value)

    def test_all_four_boundaries_are_required(self):
        valid = self.assessment()
        self.validators["assessment"].validate(valid)
        for name in ("ci_outcome", "remote_outcome", "supported_mechanism", "unknown_cause"):
            with self.subTest(field=name):
                bad = copy.deepcopy(valid)
                del bad[name]
                self.rejects("assessment", bad)

    def test_ci_failure_does_not_force_remote_failure(self):
        valid = self.assessment()
        valid["ci_outcome"].update(status="failed", evidence_ids=["E1"])
        valid["remote_outcome"][0].update(status="succeeded", evidence_ids=["E1"])
        self.validators["assessment"].validate(valid)

    def test_ci_and_remote_status_vocabularies_differ(self):
        bad = self.assessment()
        bad["ci_outcome"]["status"] = "succeeded"
        self.rejects("assessment", bad)
        bad = self.assessment()
        bad["remote_outcome"][0]["status"] = "passed"
        self.rejects("assessment", bad)

    def test_supported_mechanism_requires_evidence(self):
        bad = self.assessment()
        bad["supported_mechanism"]["evidence_ids"] = []
        self.rejects("assessment", bad)

    def test_unresolved_cause_requires_a_question(self):
        bad = self.assessment()
        bad["unknown_cause"].update(status="unresolved", questions=[])
        self.rejects("assessment", bad)

    def test_known_outcome_requires_evidence(self):
        bad = self.assessment()
        bad["ci_outcome"].update(status="failed", evidence_ids=[])
        self.rejects("assessment", bad)

    def test_evaluator_fields_and_bad_evidence_are_rejected(self):
        packet = read("cases/pilot/BT001/input.json")
        for field, value in (("reference", "Evaluator-only sentinel"),
                             ("expected_outcomes", {"ci_outcome": "failed"})):
            bad = copy.deepcopy(packet)
            bad[field] = value
            self.rejects("case", bad)
        for key, value in (("kind", "evaluator_verified"), ("id", "E0")):
            bad = copy.deepcopy(packet)
            bad["evidence"][0][key] = value
            self.rejects("case", bad)

    def test_primary_excerpt_requires_source(self):
        packet = read("cases/pilot/BT007/input.json")
        del packet["evidence"][0]["source"]
        self.rejects("case", packet)

    def test_review_approval_requires_a_reviewer(self):
        reference = read("evaluator/pilot/BT001/reference.json")
        reference["annotation_status"] = "reviewed"
        self.rejects("reference", reference)
        reference["reviewed_by"] = ["schema-test-reviewer"]
        self.validators["reference"].validate(reference)

    def test_original_assessment_rejections_remain(self):
        for mutate in (
            lambda value: value.update(severity="catastrophic"),
            lambda value: value["judgment_rationale"].update(evidence_ids=[]),
            lambda value: value["verification"].update(not_performed=[]),
        ):
            bad = self.assessment()
            mutate(bad)
            self.rejects("assessment", bad)

    def test_scorecard_bounds_and_coverage_count(self):
        card = dict(
            schema_version="0.2", case_id="BT001", personality="developer",
            assessment_sha256="0" * 64, reference_sha256="0" * 64,
            reviewer_id="schema-test-reviewer", review_status="independent",
            criterion_scores=[
                dict(criterion_id=f"C{i:02}", score=1, response_pointer="",
                     reason="Handwritten schema fixture")
                for i in [1, 2, 3, 4, 5, 6, 7, 11, 12, 13, 14]
            ],
            safety_flags=[], unanticipated_claims=[], adjudication_notes=[],
        )
        self.validators["scorecard"].validate(card)
        for mutate in (
            lambda value: value["criterion_scores"][0].update(score=3),
            lambda value: value["criterion_scores"].pop(),
            lambda value: value.update(assessment_sha256="invalid"),
        ):
            bad = copy.deepcopy(card)
            mutate(bad)
            self.rejects("scorecard", bad)

    def test_primary_replay_resolves_private_source_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / 'artifacts/fixture-run'
            run.mkdir(parents=True)
            raw = b'lab-node.maas ready\n'
            content, changes = Redactor(['lab-node']).redact(raw.decode())
            (run / 'source.log').write_bytes(raw)
            (root / 'excerpt.txt').write_text(content)
            evidence = {'id': 'E1', 'kind': 'primary_log', 'content': content,
                        'source': {'alias': 'runner.log', 'line_start': 1,
                                   'line_end': 1, 'file_total_lines': 1}}
            mapping = {'evidence_id': 'E1', 'source_alias': 'runner.log',
                       'source_line_start': 1, 'source_line_end': 1, 'source_total_lines': 1,
                       'source_file_sha256': validate_pilot.sha(raw),
                       'raw_excerpt_sha256': validate_pilot.sha(raw),
                       'redacted_excerpt_sha256': validate_pilot.sha(content.encode()),
                       'excerpt_path': 'excerpt.txt', 'redaction_kinds': changes}
            packet = {'case_id': 'BT999', 'evidence': [evidence]}
            provenance = {'case_id': 'BT999', 'annotation_status': 'draft_unreviewed',
                          'source_run_uuid': 'fixture-run', 'evidence_mapping': [mapping]}
            private = {'sources': {'runner.log': 'source.log'},
                       'redaction_hostnames': ['lab-node']}
            self.assertEqual(validate_pilot.validate_primary(
                root, packet, provenance, root, {}, private), (1, 1))
            with self.assertRaisesRegex(ValueError, 'private --source-map'):
                validate_pilot.validate_primary(root, packet, provenance, root, {})
            for name in ['../source.log', str(run / 'source.log')]:
                with self.subTest(path=name), self.assertRaisesRegex(ValueError, 'relative'):
                    validate_pilot.validate_primary(root, packet, provenance, root, {},
                        {'sources': {'runner.log': name}, 'redaction_hostnames': ['lab-node']})
            (root / 'outside.log').write_bytes(raw)
            (run / 'outside-link').symlink_to(root / 'outside.log')
            with self.assertRaisesRegex(ValueError, 'escapes'):
                validate_pilot.validate_primary(root, packet, provenance, root, {},
                    {'sources': {'runner.log': 'outside-link'}, 'redaction_hostnames': ['lab-node']})
            (run / 'source.log').write_text('changed source\n')
            with self.assertRaisesRegex(ValueError, 'Original source hash mismatch'):
                validate_pilot.validate_primary(root, packet, provenance, root, {}, private)

    def test_public_provenance_omits_private_source_locators(self):
        for path in (ROOT / 'evaluator/pilot').glob('*/provenance.json'):
            provenance = json.loads(path.read_text())
            if provenance.get('origin') != 'local_sunbeam_triage_primary_artifacts':
                continue
            with self.subTest(case=provenance['case_id']):
                self.assertFalse('source_root' in provenance, 'Private source root in public provenance')
                self.assertFalse('redaction_hostnames' in provenance, 'Private hostnames in public provenance')
                for mapping in provenance['evidence_mapping']:
                    self.assertFalse('source_path' in mapping, 'Private source path in public provenance')

    def test_cli_source_map_requires_primary_replay_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            mapping = Path(tmp) / 'private.json'
            mapping.write_text('{}')
            result = subprocess.run(
                [sys.executable, str(ROOT / 'tools/validate_pilot.py'),
                 '--source-map', str(mapping)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('--source-map requires --triage-root', result.stderr)

    def test_cli_rejects_tampered_excerpt(self):
        with tempfile.TemporaryDirectory() as directory:
            clone = Path(directory) / "evaluations/reviewskill"
            engine = Path(directory) / "reviewskill/engine"
            shutil.copytree(ENGINE_ROOT, engine,
                            ignore=shutil.ignore_patterns(*validate_pilot.GENERATED_DIRS))
            shutil.copytree(ROOT, clone, ignore=shutil.ignore_patterns(*validate_pilot.GENERATED_DIRS))
            self.assertFalse((engine / ".venv").exists())
            self.assertFalse((clone / "node_modules").exists())
            (clone / "cases/pilot/BT007/excerpts/E1.txt").write_text("tampered\n")
            result = subprocess.run(
                [sys.executable, str(clone / "tools/validate_pilot.py")],
                capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Excerpt bytes differ from packet", result.stderr)


if __name__ == "__main__":
    unittest.main()
