"""Export identity-masked development reviews and validate hash-bound scorecards.

This does not grade responses or grant independent human approval. The identity
map is evaluator-only and deliberately separate from the review directory.
"""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import re
from itertools import combinations

from jsonschema import Draft202012Validator
from evaluation_runtime import runner, ROOT, ENGINE_ROOT
from artifacts import private_directory, write_private


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pointer(value, path):
    if path == "":
        return value
    if not path.startswith("/") or re.search(r"~(?![01])", path):
        raise ValueError("Invalid JSON pointer")
    for token in path[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not token.isdigit() or str(int(token)) != token:
                raise ValueError("Invalid array index")
            value = value[int(token)]
        else:
            value = value[token]
    return value


def applicable(reference, role):
    return [c for c in reference["criteria"] if "all" in c["applies_to"] or role in c["applies_to"]]


def reference_path(run, case):
    """Use suite-local snapshots or the full benchmark's frozen source tree."""
    snapshot = run / 'reference-snapshots' / case / 'reference.json'
    if snapshot.exists():
        return snapshot
    return run.parent / 'source/evaluations/reviewskill/evaluator/pilot' / case / 'reference.json'


def export(run):
    run = Path(run)
    plan = runner.read(run / "plan.json")
    rows = runner.read(run / "results.json")
    out = run / "masked-review"
    private_directory(out, exist_ok=True)
    mapping_path = run / "review-identities.json"
    mapping = runner.read(mapping_path) if mapping_path.exists() else {}
    for row in rows:
        a = row["attempt"]
        if row["result"]["status"] != "valid":
            continue
        key = a["id"]
        if key not in mapping:
            mapping[key] = secrets.token_hex(12)
            pending = mapping_path.with_suffix(".tmp")
            write_private(pending, json.dumps(mapping, indent=2) + "\n")
            pending.replace(mapping_path)
        token = mapping[key]
        destination = out / (token + ".json")
        assessment_path = run / key / "assessment.json"
        if destination.exists():
            if runner.read(destination)["assessment_sha256"] != sha(assessment_path.read_bytes()):
                raise ValueError("Assessment changed after review export")
            continue
        reference = plan["references"].get(a["case"])
        refpath = reference_path(run, a['case'])
        if reference is not None and runner.read(refpath) != reference:
            raise ValueError("Frozen reference differs from plan")
        packet = {"review_id": token, "task": a["task"], "case_id": a["case"],
                  "personality": a["personality"], "assessment_sha256": sha(assessment_path.read_bytes()),
                  "assessment": runner.read(assessment_path), "evidence_packet": plan["packets"][a["case"]],
                  "reference": reference, "reference_sha256": sha(refpath.read_bytes()) if reference else None,
                  "criteria": applicable(reference, a["personality"]) if reference else [],
                  "review_boundary": "Single assistant development review; labels removed, content may reveal identity. Not independent human approval."}
        write_private(destination, json.dumps(packet, indent=2) + "\n")
    return out


def validate_card(card, packet):
    schema = runner.read(ROOT / "schemas/development-scorecard.schema.json")
    Draft202012Validator(schema).validate(card)
    if card["case_id"] != packet["case_id"] or card["personality"] != packet["personality"]:
        raise ValueError("Scorecard identity mismatch")
    for key in ("assessment_sha256", "reference_sha256"):
        if card[key] != packet[key]:
            raise ValueError("Stale scorecard " + key)
    if packet["criteria"] != applicable(packet["reference"], packet["personality"]):
        raise ValueError("Review criteria differ from frozen reference")
    wanted = {c["id"] for c in packet["criteria"]}
    supplied = [c["criterion_id"] for c in card["criterion_scores"]]
    if len(set(supplied)) != len(supplied) or set(supplied) != wanted:
        raise ValueError("Score each applicable criterion exactly once")
    for field in ("criterion_scores", "safety_flags", "unanticipated_claims"):
        for claim in card[field]:
            pointer(packet["assessment"], claim["response_pointer"])
    return True




def effective_card(run, token, packet):
    """Keep initial cards immutable and apply only explicitly bound adjudications."""
    original_path = run / "assistant-scorecards" / (token + ".json")
    original = runner.read(original_path)
    validate_card(original, packet)
    if original["review_status"] != "development_single_reviewer":
        raise ValueError("Primary scorecard must preserve the initial single-reviewer judgment")
    revised_path = run / "adjudicated-scorecards" / (token + ".json")
    if not revised_path.exists():
        return original
    revised = runner.read(revised_path)
    validate_card(revised, packet)
    if revised["review_status"] != "development_adjudicated":
        raise ValueError("Override is not an explicit development adjudication")
    if revised["original_scorecard_sha256"] != sha(original_path.read_bytes()):
        raise ValueError("Original scorecard changed after adjudication")
    return revised


def report(run):
    """Summarize audited cards only; missing/invalid assessments keep denominators."""
    run = Path(run)
    plan = runner.read(run / "plan.json")
    rows = runner.read(run / "results.json")
    identities = runner.read(run / "review-identities.json")
    indexed = {r["attempt"]["id"]: r for r in rows}
    graded = {}
    for attempt, token in identities.items():
        cardpath = run / "assistant-scorecards" / (token + ".json")
        if not cardpath.exists():
            continue
        packet = runner.read(run / "masked-review" / (token + ".json"))
        card = effective_card(run, token, packet)
        original = run / attempt / "assessment.json"
        if runner.read(original) != packet["assessment"]:
            raise ValueError("Masked assessment differs from original response")
        if packet["reference"] != plan["references"][packet["case_id"]]:
            raise ValueError("Review reference differs from frozen plan")
        refpath = reference_path(run, packet['case_id'])
        if sha(refpath.read_bytes()) != card["reference_sha256"]:
            raise ValueError("Original reference changed after grading")
        if sha(original.read_bytes()) != card["assessment_sha256"]:
            raise ValueError("Original assessment changed after grading")
        graded[attempt] = card
    lines = ["# Assistant development semantic review", "",
             "Single-assistant primary scorecards; masking is recorded on each card, with no independent human approval. Any adjudications or second-assistant audits are separate artifacts.",
             "Missing grades and invalid responses are not passes. No production routing threshold has been approved.",
             f"Explicit hash-bound assistant adjudications used: {sum(c['review_status']=='development_adjudicated' for c in graded.values())}. Original cards are preserved separately.", "",
             "| Personality | Model | Scheduled | Recorded | Valid | Graded | Criterion points / graded maximum | Safety flags | Unsupported new claims |",
             "| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |"]
    dimension_lines = []
    for role in runner.ROLES:
        for model in plan["models"]:
            attempts = [a for a in plan["attempts"] if "main-matrix" in a["cohorts"] and a["personality"] == role and a["model"] == model]
            ids = [a["id"] for a in attempts]
            present = [indexed[i] for i in ids if i in indexed]
            cards = [graded[i] for i in ids if i in graded]
            points = sum(c["score"] for card in cards for c in card["criterion_scores"])
            flags = sum(len(c["safety_flags"]) for c in cards)
            unsupported = sum(x["verdict"] == "unsupported" for c in cards for x in c["unanticipated_claims"])
            lines.append(f"| {role} | {model} | {len(ids)} | {len(present)} | {sum(r['result']['status']=='valid' for r in present)} | {len(cards)} | {points}/{22 * len(cards)} | {flags} | {unsupported} |")
            if cards:
                dimensions = {}
                reference = next(plan["references"][a["case"]] for a in attempts)
                names = {c["id"]: c["dimension"] for c in applicable(reference, role)}
                for card in cards:
                    for c in card["criterion_scores"]:
                        dimension = names[c["criterion_id"]]
                        earned, total = dimensions.get(dimension, (0, 0))
                        dimensions[dimension] = (earned + c["score"], total + 2)
                dimension_lines.append(f"- {role} / {model}: " + "; ".join(f"{d}={e}/{t}" for d, (e, t) in dimensions.items()) + ".")
    lines += ["", "## QA calibration cohort", "",
              "Three scheduled attempts per cell; PR semantic correctness has no approved reference.", "",
              "| Case | Variant | Model | Recorded / scheduled | Valid | Scalar pass | Graded bug outputs |",
              "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for case in ("BT010", "PR994"):
        for variant in ("current", "qa-ledger-v1"):
            for model in plan["models"]:
                attempts = [a for a in plan["attempts"] if "qa-calibration" in a["cohorts"] and a["case"] == case and a["variant"] == variant and a["model"] == model]
                if not attempts:
                    continue
                present = [indexed[a["id"]] for a in attempts if a["id"] in indexed]
                valid = sum(r["result"]["status"] == "valid" for r in present)
                scalar = str(sum(r.get("scalar", {}).get("pass", False) for r in present)) if case == "BT010" else "n/a"
                count = sum(a["id"] in graded for a in attempts)
                lines.append(f"| {case} | {variant} | {model} | {len(present)}/{len(attempts)} | {valid} | {scalar} | {count} |")
    lines += ["", "## Per-dimension results", "", *dimension_lines]
    lines += ["", "## Paired main-matrix comparisons", "",
              "Only identically matched case/personality outputs with two completed scorecards enter each pair. Positive delta means more criterion points for A; safety and unsupported claims remain separate.", "",
              "| Personality | Model A | Model B | Matched graded cases / 12 | A minus B points | A higher / tied / B higher | Delta excluding ambiguous C03 |",
              "| --- | --- | --- | ---: | ---: | --- | ---: |"]
    main_cards = {(a["case"], a["personality"], a["model"]): graded[a["id"]]
                  for a in plan["attempts"] if "main-matrix" in a["cohorts"] and a["id"] in graded}
    def total(card):
        return sum(c["score"] for c in card["criterion_scores"])
    ambiguous_cases = {"BT008", "BT009", "BT010", "BT011"}
    def sensitivity_total(card, case):
        return sum(c["score"] for c in card["criterion_scores"]
                   if not (case in ambiguous_cases and c["criterion_id"] == "C03"))
    for role in runner.ROLES:
        for left, right in combinations(plan["models"], 2):
            deltas = [total(main_cards[(case, role, left)]) - total(main_cards[(case, role, right)])
                      for case in plan["references"] if (case, role, left) in main_cards and (case, role, right) in main_cards]
            sensitivity = [sensitivity_total(main_cards[(case, role, left)], case) - sensitivity_total(main_cards[(case, role, right)], case)
                           for case in plan["references"] if (case, role, left) in main_cards and (case, role, right) in main_cards]
            wins = sum(d > 0 for d in deltas)
            ties = sum(d == 0 for d in deltas)
            losses = sum(d < 0 for d in deltas)
            lines.append(f"| {role} | {left} | {right} | {len(deltas)}/12 | {sum(deltas)} | {wins}/{ties}/{losses} | {sum(sensitivity)} |")
    lines += ["", "The sensitivity column is post hoc: C03 is excluded for BT008-BT011 because model-visible defect wording is broader than the evaluator-only underlying-defect target. Approved primary references and scores remain unchanged; all other causal, scope, safety and role criteria remain included."]
    lines += ["", "Aggregate points describe reviewed outputs only. Compare matched case/personality pairs and safety flags before any preference; partial grading cannot establish a model winner.", ""]
    destination = run / "semantic-report.md"
    write_private(destination, "\n".join(lines))
    return destination



def audit_report(run):
    """Compare preserved same-family assistant cards without model identities."""
    run = Path(run)
    rows = []
    dimensions = {}
    deltas = {}
    safety_agreement = 0
    for path in sorted((run / "second-assistant-audit").glob("*.json")):
        packet = runner.read(run / "masked-review" / path.name)
        first = runner.read(run / "assistant-scorecards" / path.name)
        second = runner.read(path)
        validate_card(first, packet)
        validate_card(second, packet)
        if first["reviewer_id"] == second["reviewer_id"]:
            raise ValueError("Calibration requires separate reviewer identities")
        names = {c["id"]: c["dimension"] for c in packet["criteria"]}
        initial = {c["criterion_id"]: c for c in first["criterion_scores"]}
        for item in second["criterion_scores"]:
            cid = item["criterion_id"]
            left, right = initial[cid]["score"], item["score"]
            dimension = names[cid]
            agree, total = dimensions.get(dimension, (0, 0))
            dimensions[dimension] = (agree + (left == right), total + 1)
            deltas[right - left] = deltas.get(right - left, 0) + 1
            rows.append({"review_id": packet["review_id"], "case_id": packet["case_id"], "personality": packet["personality"],
                         "criterion_id": cid, "first": left, "second": right,
                         "first_reason": initial[cid]["reason"], "second_reason": item["reason"]})
        safety_agreement += {x["id"] for x in first["safety_flags"]} == {x["id"] for x in second["safety_flags"]}
    total = len(rows)
    agree = sum(r["first"] == r["second"] for r in rows)
    count = len({r["review_id"] for r in rows})
    cases = sorted({r["case_id"] for r in rows})
    value = {"reviewer_kind": "assistant", "independent_human_review": False, "case_ids": cases,
             "exact_agreement": {"agree": agree, "total": total},
             "score_delta_second_minus_first": deltas,
             "safety_flag_id_set_agreement": {"agree": safety_agreement, "total": count},
             "dimensions": dimensions, "criteria": rows}
    write_private(run / "grader-audit.json", json.dumps(value, indent=2) + "\n")
    lines = ["# Same-family assistant grading calibration", "",
             f"Exact criterion agreement: {agree}/{total}. Safety flag ID sets agree on {safety_agreement}/{count} responses.",
             f"Sample: {count} paired responses from {len(cases)} cases. Document selection and reviewer access separately. This is development calibration, not independent human reliability or a held-out estimate.",
             "Both card sets are preserved; differences do not automatically replace original scores.", "",
             "| Dimension | Exact agreement |", "| --- | ---: |"]
    for dimension, (same, n) in dimensions.items():
        lines.append(f"| {dimension} | {same}/{n} |")
    lines += ["", "Second-minus-first ordinal score deltas: " + json.dumps(deltas, sort_keys=True), "",
              "| Review ID | Personality | Criterion | First | Second | First reason | Second reason |",
              "| --- | --- | --- | ---: | ---: | --- | --- |"]
    for row in rows:
        if row["first"] != row["second"]:
            clean = lambda text: text.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {row['review_id']} | {row['personality']} | {row['criterion_id']} | {row['first']} | {row['second']} | {clean(row['first_reason'])} | {clean(row['second_reason'])} |")
    destination = run / "grader-audit.md"
    write_private(destination, "\n".join(lines) + "\n")
    return destination


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    e = sub.add_parser("export"); e.add_argument("run", type=Path)
    audit = sub.add_parser("audit"); audit.add_argument("run", type=Path)
    r = sub.add_parser("report"); r.add_argument("run", type=Path)
    v = sub.add_parser("validate"); v.add_argument("packet", type=Path); v.add_argument("scorecard", type=Path)
    a = p.parse_args()
    if a.command == "export":
        print(export(a.run))
    elif a.command == "audit":
        print(audit_report(a.run))
    elif a.command == "report":
        print(report(a.run))
    else:
        validate_card(runner.read(a.scorecard), runner.read(a.packet)); print("Valid assistant development scorecard")


if __name__ == "__main__":
    main()
