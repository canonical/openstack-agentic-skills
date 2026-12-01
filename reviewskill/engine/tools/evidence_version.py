"""Version identity without consulting evaluator metadata or mutable remote state."""
import hashlib
import json
from pathlib import Path
from artifacts import private_directory, write_private
from urllib.parse import quote, urlsplit


def packet_digest(packet):
    return hashlib.sha256(json.dumps(packet, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def https_link(value):
    if not isinstance(value, str) or any(c.isspace() or c in "<>()[]" for c in value):
        raise ValueError("Expected an HTTPS source link without Markdown/control characters")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Expected an HTTPS source link without credentials")
    return value


def version_identity(task, packet):
    value = {"packet_sha256": packet_digest(packet), "permalink": None,
             "permalink_status": "unavailable"}
    if task == "pr-review" and packet.get("url"):
        from pr_evidence import parse_url
        owner, repo, _ = parse_url(packet["url"])
        value.update(permalink=f"https://github.com/{owner}/{repo}/commit/{packet['head_sha']}",
                     permalink_status="pinned_commit", revision=packet['head_sha'])
    elif task == "bug-triage":
        supplied = packet.get("evidence_version", {})
        for name in ("source_url", "permalink"):
            if supplied.get(name):
                value[name] = https_link(supplied[name])
        if value["permalink"]:
            value["permalink_status"] = "supplied_not_independently_verified"
    return value


def version_lines(task, packet, artifact_dir=None):
    value = version_identity(task, packet)
    lines = []
    if value["permalink"]:
        lines.append(f"Analyzed version: [source permalink]({value['permalink']}).")
        if value['permalink_status'] == 'supplied_not_independently_verified':
            lines.append("Bug version permalink was supplied by the caller; its immutability was not independently verified.")
    else:
        lines.append("**No hosted version permalink supplied.** A mutable bug/PR page is not an immutable evidence version.")
    if value.get('source_url'):
        lines.append(f"Source page (may change): [source]({value['source_url']}).")
    lines.append(f"Analyzed packet SHA-256 (canonical JSON): `{value['packet_sha256']}`.")
    if artifact_dir:
        snapshot = Path(artifact_dir).resolve() / "evidence" / value['packet_sha256'] / "packet.json"
        private_directory(snapshot.parent, exist_ok=True)
        encoded = json.dumps(packet, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if snapshot.exists() and snapshot.read_text() != encoded:
            raise ValueError("Existing content-addressed snapshot differs")
        write_private(snapshot, encoded)
        lines.append(f"Exact local evidence snapshot: [packet.json]({snapshot}). Local links must be hosted before external posting.")
    return lines


def finding_link(packet, finding):
    from pr_evidence import parse_url
    owner, repo, _ = parse_url(packet['url'])
    revision = packet['head_sha'] if finding['side'] == 'head' else packet['merge_base_sha']
    return f"https://github.com/{owner}/{repo}/blob/{revision}/{quote(finding['path'], safe='/')}#L{finding['line']}"
