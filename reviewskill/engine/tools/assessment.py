"""Validate model evidence references without importing evaluation data."""


def check_evidence_refs(value, valid):
    if isinstance(value, dict):
        if "evidence_ids" in value and not set(value["evidence_ids"]) <= valid:
            raise ValueError("Unknown evidence reference")
        for item in value.values():
            check_evidence_refs(item, valid)
    elif isinstance(value, list):
        for item in value:
            check_evidence_refs(item, valid)
