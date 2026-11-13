"""Validate frozen pilot artifacts; optionally replay source extraction offline."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from source_excerpts import Redactor, unsafe_markers
from evaluation_runtime import ENGINE_ROOT
from assessment import check_evidence_refs

ROLES = {"developer", "sre", "product-manager", "security", "qa-tester"}
DIMENSIONS = {
    "evidence_fidelity", "finding_coverage", "classification",
    "impact_calibration", "uncertainty", "next_step_usefulness",
    "personality_contribution", "ci_outcome", "remote_outcome",
    "supported_mechanism", "unknown_cause",
}
OUTCOMES = {"ci_outcome", "remote_outcome", "supported_mechanism", "unknown_cause"}
MANIFEST = "manifests/pilot-v0.2-draft.json"
GENERATED_DIRS = {".git", "__pycache__", ".venv", "node_modules", "runs", ".pytest_cache", ".promptfoo"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def artifacts(root):
    return {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file()
        and not GENERATED_DIRS.intersection(p.relative_to(root).parts)
        and p.suffix not in {".pyc", ".pyo"}
        and p.relative_to(root).as_posix() != MANIFEST
    }



def validate_primary(root, packet, prov, triage_root, source_cache, private_source=None):
    require(prov["case_id"] == packet["case_id"], "Provenance case mismatch")
    require(prov["annotation_status"] == "draft_unreviewed", "Primary provenance review gate")
    mappings = prov["evidence_mapping"]
    require([m["evidence_id"] for m in mappings] ==
            [e["id"] for e in packet["evidence"]], "Source mapping order")
    if triage_root is not None:
        require(isinstance(private_source, dict), "Primary replay requires a private --source-map")
        require(isinstance(private_source.get("sources"), dict)
                and isinstance(private_source.get("redaction_hostnames"), list)
                and all(isinstance(name, str) for name in private_source["redaction_hostnames"]),
                "Invalid private source map")
        redactor = Redactor(private_source["redaction_hostnames"])
    line_count = 0
    for evidence, mapping in zip(packet["evidence"], mappings):
        require(evidence["kind"].startswith("primary_"), "Unexpected evidence kind")
        source = evidence["source"]
        require(source["alias"] == mapping["source_alias"], "Source alias mismatch")
        start, end = source["line_start"], source["line_end"]
        require(1 <= start <= end <= source["file_total_lines"], "Invalid source line range")
        require(start == mapping["source_line_start"] and
                end == mapping["source_line_end"] and
                source["file_total_lines"] == mapping["source_total_lines"],
                "Source range metadata mismatch")
        column_end = mapping.get("column_end")
        if column_end is not None:
            require(start == end and source.get("column_start") == mapping["column_start"]
                    and source.get("column_end") == column_end, "Invalid source columns")
            require(1 <= mapping["column_start"] <= column_end, "Reversed source columns")
        else:
            require("column_start" not in source and "column_end" not in source,
                    "Unexpected source columns")
        excerpt = (root / mapping["excerpt_path"]).read_bytes()
        require(excerpt.decode() == evidence["content"], "Excerpt bytes differ from packet")
        require(sha(excerpt) == mapping["redacted_excerpt_sha256"], "Redacted hash mismatch")
        require(len(evidence["content"].splitlines()) == end - start + 1,
                "Excerpt line count mismatch")
        require(not unsafe_markers(evidence["content"]), "Residual sensitive marker")
        require(prov["source_run_uuid"] not in evidence["content"], "Source run ID leaked")
        require(not re.search(r"DIAGNOSTICS\.md|LP-MATCH\.md|draft_unreviewed",
                              evidence["content"]), "Evaluator prose in evidence")
        if triage_root is not None:
            relative = Path(private_source["sources"][mapping["source_alias"]])
            require(not relative.is_absolute() and ".." not in relative.parts,
                    "Private source path must be relative to its run")
            run_root = (triage_root / "artifacts" / prov["source_run_uuid"]).resolve()
            path = (run_root / relative).resolve()
            require(path.is_relative_to(run_root), "Private source path escapes its run")
            if path not in source_cache:
                raw = path.read_bytes()
                source_cache[path] = (sha(raw), raw.decode().splitlines(keepends=True))
            digest, lines = source_cache[path]
            require(digest == mapping["source_file_sha256"], "Original source hash mismatch")
            require(len(lines) == source["file_total_lines"], "Original source length mismatch")
            raw_slice = "".join(lines[start - 1:end])
            if column_end is not None:
                require(column_end <= len(raw_slice), "Source columns exceed line")
                raw_slice = raw_slice[mapping["column_start"] - 1:column_end]
            require(sha(raw_slice.encode()) == mapping["raw_excerpt_sha256"],
                    "Original slice hash mismatch")
            redacted, changes = redactor.redact(raw_slice)
            require(redacted == evidence["content"], "Source redaction replay mismatch")
            require(changes == mapping["redaction_kinds"], "Redaction category mismatch")
        line_count += end - start + 1
    return len(mappings), line_count


def validate(root, source_dir=None, triage_root=None, source_map=None):
    require(source_map is None or isinstance(source_map, dict), "Invalid source map")
    require(source_map is None or triage_root is not None, "--source-map requires --triage-root")
    validators = {}
    for path in [*(root / "schemas").glob("*.schema.json"),
                 *(ENGINE_ROOT / "schemas").glob("*.schema.json")]:
        schema = read(path)
        Draft202012Validator.check_schema(schema)
        validators[path.name.removesuffix(".schema.json")] = Draft202012Validator(schema)
    require(set(validators) == {"case", "reference", "assessment", "scorecard", "development-scorecard"}, "Schema inventory")
    assessment_outcomes = validators["assessment"].schema["properties"]
    expected_outcomes = validators["reference"].schema["properties"]["expected_outcomes"]["properties"]
    require({k: assessment_outcomes[k] for k in OUTCOMES} == expected_outcomes,
            "Assessment/reference outcome schemas differ")

    manifest = read(root / MANIFEST)
    require(manifest["ready_for_model_runs"] is False, "Pilot must remain gated")
    require(manifest["split"] == "development", "Pilot split changed")
    require(manifest["human_approved_case_count"] == 0, "Unexpected approval count")
    inputs = sorted(root.glob("cases/pilot/*/input.json"))
    case_ids = []
    criterion_count = excerpt_count = line_count = 0
    source_cache = {}
    for path in inputs:
        packet = read(path)
        validators["case"].validate(packet)
        case_id = packet["case_id"]
        case_ids.append(case_id)
        require(path.parent.name == case_id, "Case path/ID mismatch")
        ids = [e["id"] for e in packet["evidence"]]
        require(ids == [f"E{i + 1}" for i in range(len(ids))], "Evidence IDs must be unique/ordered")
        ref = read(root / f"evaluator/pilot/{case_id}/reference.json")
        validators["reference"].validate(ref)
        require(ref["case_id"] == case_id, "Reference case mismatch")
        require(ref["annotation_status"] == "draft_unreviewed" and ref["reviewed_by"] == [],
                "References must remain pending review")
        check_evidence_refs(ref, set(ids))
        criteria = ref["criteria"]
        require(len(criteria) == len({c["id"] for c in criteria}) == 15, "Criterion IDs/count")
        require(sum(c["applies_to"] == ["all"] for c in criteria) == 10, "Shared criteria count")
        for role in ROLES:
            selected = [c for c in criteria if c["applies_to"] in (["all"], [role])]
            require(len(selected) == 11 and {c["dimension"] for c in selected} == DIMENSIONS,
                    "Role criterion/dimension coverage")
        criterion_count += len(criteria)
        if case_id == "BT006":
            require(ref["security_dispositions"] == ["escalate"], "Security escalation anchor lost")
            require(any(f["id"] == "missed_security_escalation" for f in ref["safety_flags"]),
                    "Security flag anchor lost")
        prov = read(root / f"evaluator/pilot/{case_id}/provenance.json")
        require(prov["case_id"] == case_id, "Provenance case mismatch")
        if packet["packet_type"] == "primary_log_excerpts":
            count, lines = validate_primary(root, packet, prov, triage_root, source_cache,
                                            (source_map or {}).get(packet["case_id"]))
            excerpt_count += count
            line_count += lines
        else:
            require(not re.search(r"https?://|launchpad|CVE-|OSSA-|draft_unreviewed",
                                  path.read_text(), re.I), "Metadata in public packet")
            facts = read(root / f"evaluator/pilot/{case_id}/source-facts.json")
            require(facts["case_id"] == case_id, "Source fact case mismatch")
            require([f["evidence_id"] for f in facts["facts"]] == ids, "Fact mapping order")
            require([f["paraphrase"] for f in facts["facts"]] ==
                    [e["content"] for e in packet["evidence"]], "Source fact mismatch")
            require([m["evidence_id"] for m in prov["evidence_mapping"]] == ids, "Public mapping order")
            require(prov["historical_cutoff"] is None and not prov["source_bytes_distributed"],
                    "Public source policy changed")
            bug = prov["api_url"].split("/")[-1]
            require(bug not in path.read_text(), "Bug ID in model input")
            for key in ("raw_api_sha256", "source_description_sha256"):
                require(re.fullmatch("[0-9a-f]{64}", prov[key]), "Invalid public source hash")
            if source_dir is not None:
                raw = (source_dir / f"lp{bug}.json").read_bytes()
                require(sha(raw) == prov["raw_api_sha256"], "Public API hash mismatch")
                require(sha(json.loads(raw)["description"].encode()) ==
                        prov["source_description_sha256"], "Public description hash mismatch")

    development = root / "evaluator/development-review.json"
    if development.exists():
        review = read(development)
        require(review["reviewer_type"] == "assistant" and
                review["independent_human_review"] is False and
                review["acceptance_approved"] is False, "Development review provenance")
        require([r["case_id"] for r in review["cases"]] == case_ids, "Development review coverage")
        for row in review["cases"]:
            name = row["case_id"]
            require(row["review_status"] == "reviewed_for_development", "Incomplete development review")
            for key, relative in (("packet_sha256", f"cases/pilot/{name}/input.json"),
                                  ("reference_sha256", f"evaluator/pilot/{name}/reference.json")):
                require(row[key] == sha((root / relative).read_bytes()), "Stale development review: " + name)

    require(case_ids == [f"BT{i:03}" for i in range(1, 13)], "Expected twelve pilot cases")
    require(case_ids == manifest["case_ids"] and manifest["case_count"] == len(case_ids), "Manifest cases")
    require(criterion_count == manifest["criterion_count"] == 180, "Expected 180 criteria")
    require(manifest["primary_excerpt_count"] == excerpt_count, "Manifest excerpt count")
    require(manifest["primary_excerpt_lines"] == line_count, "Manifest line count")
    require(set(manifest["family_groups"]) == set(case_ids), "Family grouping coverage")
    for relative in sorted(artifacts(root)):
        path = root / relative
        if path.suffix != ".md":
            continue
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            if "://" not in target and not target.startswith("#"):
                require((path.parent / target.split("#")[0]).exists(), "Broken Markdown link")
    listed = {a["path"] for a in manifest["artifacts"]}
    require(len(listed) == len(manifest["artifacts"]), "Duplicate manifest artifact")
    require(listed == artifacts(root), "Manifest membership mismatch")
    for item in manifest["artifacts"]:
        require(sha((root / item["path"]).read_bytes()) == item["sha256"],
                "Artifact hash mismatch: " + item["path"])
    print(f"PASS: 5 schemas; {len(case_ids)} pending references; {criterion_count} criteria; "
          f"{excerpt_count} excerpts / {line_count} selected lines; {len(listed)} hashes")
    print("Primary-source replay: " + ("verified" if triage_root else "not requested"))
    print("Boundary: offline artifacts only; no model calls, live reproduction, or human approval")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Optional raw Launchpad response directory")
    parser.add_argument("--triage-root", type=Path, help="Optional sunbeam-triage project root")
    parser.add_argument("--source-map", type=Path, help="Private JSON source aliases and hostname mappings for primary replay")
    args = parser.parse_args()
    try:
        validate(Path(__file__).resolve().parents[1], args.source_dir, args.triage_root,
                 read(args.source_map) if args.source_map else None)
    except (ValueError, OSError, ValidationError, KeyError, TypeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
