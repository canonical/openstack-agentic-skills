"""Read-only, exact-revision GitHub PR snapshots. Never check out or execute PR code."""
import ast
import fnmatch
import functools
import hashlib
import json
import os
import posixpath
import re
import subprocess
import urllib.request
from pathlib import Path
from routing_policy import visibility
from artifacts import private_directory, write_private
import review_policy

PR_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)/?\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")

# Machine-generated dependency lockfiles. Their full base/head snapshots carry
# no review signal beyond the diff (which keeps every change), but dominate the
# packet: one uv.lock can double a large PR's evidence. Matched by name only —
# never by size or content, so reviewable files cannot be excluded silently.
GENERATED_FILE_PATTERNS = (
    "*.lock",
    "*.lockb",
    "go.sum",
    "gradle.lockfile",
    "npm-shrinkwrap.json",
    "package-lock.json",
    "pnpm-lock.yaml",
)

# Budget for each non-Python context lookup (Robot Framework, Go). A large Go
# package must not push the packet past max_bytes and refuse the whole review;
# files that do not fit are listed in omitted_context so reviewers see the gap.
CONTEXT_FILE_LIMIT = 20
CONTEXT_BYTE_LIMIT = 200_000
GO_PACKAGE = re.compile(r"^package\s+(\w+)", re.MULTILINE)


def is_generated_file(path):
    """Return True for machine-generated lockfiles, matched by name only."""
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in GENERATED_FILE_PATTERNS)


class ReviewRefused(ValueError):
    """An expected safety refusal with a source-free diagnostic code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def parse_url(url):
    match = PR_URL.fullmatch(url)
    if not match or any(x in {".", ".."} for x in match.groups()[:2]):
        raise ValueError("Expected an HTTPS github.com OWNER/REPO/pull/NUMBER URL")
    return match.groups()


def github(path, max_bytes=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "review-personalities"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request("https://api.github.com/" + path, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        if max_bytes is not None:
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ReviewRefused('metadata_too_large', 'Metadata exceeds collection limit')
            return json.loads(data)
        return json.load(response)


def metadata(url):
    owner, repo, number = parse_url(url)
    data = github(f"repos/{owner}/{repo}/pulls/{number}")
    for side in ("base", "head"):
        if not SHA.fullmatch(data[side]["sha"]):
            raise ValueError("Invalid GitHub revision")
    return data


def comparison(url, info, merge_base=None):
    """Identify the exact GitHub comparison, including its target branch."""
    if merge_base is None:
        owner, repo, _ = parse_url(url)
        base, head = info['base']['sha'], info['head']['sha']
        data = github(f'repos/{owner}/{repo}/compare/{base}...{head}')
        merge_base = data['merge_base_commit']['sha']
    if not isinstance(merge_base, str) or not SHA.fullmatch(merge_base):
        raise ValueError('Invalid merge base')
    return {'head_sha': info['head']['sha'], 'base_sha': info['base']['sha'],
            'merge_base_sha': merge_base, 'base_ref': info['base']['ref'],
            'base_repository': info['base']['repo']['full_name']}


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.sharedRepository=0", "-c", "credential.interactive=false",
         "-c", "core.pager=cat", "-C", str(repo), *args], stderr=subprocess.PIPE,
        timeout=180, umask=0o077, env={k: v for k, v in os.environ.items()
                          if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_CONFIG_COUNT"}},
    )


def read_blob(repo, revision, path):
    record = git(repo, "ls-tree", "-z", revision, "--", path)
    if not record:
        return None
    object_type = record.split(b"\t", 1)[0].split()[1]
    if object_type != b"blob":
        # Gitlinks name objects in another repository; never fetch or show them.
        return {"binary": True, "sha256": hashlib.sha256(record).hexdigest()}
    data = git(repo, "show", revision + ":" + path)
    if b"\0" in data:
        return {"binary": True, "sha256": hashlib.sha256(data).hexdigest()}
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return {"binary": True, "sha256": hashlib.sha256(data).hexdigest()}
    return {"content": text, "line_count": len(text.splitlines()),
            "sha256": hashlib.sha256(data).hexdigest()}


def python_modules(tree):
    """Map every dotted-name suffix of each tracked Python file to its paths."""
    modules = {}
    for path in tree:
        if path.endswith(".py"):
            bits = path[:-3].split("/")
            if bits[-1] == "__init__":
                bits = bits[:-1]
            for i in range(len(bits)):
                modules.setdefault(".".join(bits[i:]), set()).add(path)
    return modules


def imported_context(files, tree):
    """Resolve one-hop Python imports using tracked paths, without importing code."""
    wanted = set()
    modules = python_modules(tree)
    for entry in files:
        if not entry["path"].endswith(".py") or "/tests/" in "/" + entry["path"]:
            continue
        text = (entry.get("head") or {}).get("content")
        if text is None:
            continue
        try:
            nodes = ast.walk(ast.parse(text))
            for node in nodes:
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module, *(node.module + "." + alias.name for alias in node.names)]
                for name in names:
                    wanted.update(modules.get(name, ()))
        except (SyntaxError, RecursionError):
            continue
    return wanted


def robot_imports(text):
    """Yield (setting, value) for Resource and Library rows of Robot Settings sections."""
    section = None
    for line in text.splitlines():
        if line.startswith("*"):
            section = line.strip("* \t").lower()
        elif section in ("settings", "setting"):
            if line.startswith("|"):
                cells = [cell.strip() for cell in line.strip(" |").split(" | ")]
            else:
                cells = re.split(r"\t| {2,}", line.strip())
            if len(cells) > 1 and cells[0].title() in ("Resource", "Library"):
                yield cells[0].title(), cells[1]


def robot_targets(source, setting, value, tree, modules):
    """Resolve one Robot import to tracked paths; variables other than ${CURDIR} are skipped."""
    value = value.removeprefix("${CURDIR}/")
    if "${" in value:
        return []
    if setting == "Library" and "/" not in value and not value.endswith(".py"):
        # A module name, or module.ClassName, resolved like a Python import.
        names = (value, value.rpartition(".")[0])
        return sorted(set().union(*(modules.get(name, ()) for name in names)))
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), value))
    return [path] if path in tree else []


def robot_context(files, tree, read):
    """Resolve Resource and Library imports of changed Robot files, then each Resource's Libraries."""
    modules = python_modules(tree)
    changed = {entry["path"] for entry in files}
    wanted = {}

    def follow(source, text, settings):
        for setting, value in robot_imports(text):
            if setting in settings:
                for path in robot_targets(source, setting, value, tree, modules):
                    if path not in changed:
                        wanted.setdefault(path, f"Robot Framework {setting} imported by {source}")

    # Robot suites normally live under tests/, so unlike Python imports they are not skipped.
    for entry in files:
        text = (entry.get("head") or {}).get("content")
        if entry["path"].endswith((".robot", ".resource")) and text is not None:
            follow(entry["path"], text, ("Resource", "Library"))
    for path in [path for path in wanted if not path.endswith(".py")]:
        follow(path, read(path) or "", ("Library",))
    return wanted


def go_package(text):
    """Return the package clause name of Go source, or None."""
    match = GO_PACKAGE.search(text or "")
    return match.group(1) if match else None


def go_package_context(files, tree, read):
    """Add unchanged non-test Go files sharing a changed Go file's directory and package clause."""
    changed = {entry["path"] for entry in files}
    wanted = {}
    for entry in files:
        path = entry["path"]
        package = go_package((entry.get("head") or {}).get("content"))
        if not path.endswith(".go") or path.endswith("_test.go") or package is None:
            continue
        for candidate in sorted(tree):
            if (candidate.endswith(".go") and not candidate.endswith("_test.go")
                    and candidate not in changed and candidate not in wanted
                    and posixpath.dirname(candidate) == posixpath.dirname(path)
                    and go_package(read(candidate)) == package):
                wanted[candidate] = f"unchanged file in the same Go package as {path}"
    return wanted


def budgeted(found, read, label):
    """Split found context, in order, into files within the lookup budget and omitted files."""
    kept, omitted, used = {}, {}, 0
    for path, reason in found.items():
        size = len((read(path) or "").encode())
        if len(kept) < CONTEXT_FILE_LIMIT and used + size <= CONTEXT_BYTE_LIMIT:
            kept[path] = reason
            used += size
        else:
            omitted[path] = (f"{reason}; omitted by the {label} context budget "
                             f"({CONTEXT_FILE_LIMIT} files, {CONTEXT_BYTE_LIMIT} bytes)")
    return kept, omitted


def prepare(url, out, context=(), max_bytes=2_000_000, info=None, include_maintenance=False):
    owner, repository, number = parse_url(url)
    info = metadata(url) if info is None else info
    base, head = info["base"]["sha"], info["head"]["sha"]
    comparison = github(f"repos/{owner}/{repository}/compare/{base}...{head}")
    merge_base = comparison["merge_base_commit"]["sha"]
    if not SHA.fullmatch(merge_base):
        raise ValueError("Invalid merge base")
    out = Path(out)
    private_directory(out, exist_ok=False)
    bare = out / "repository.git"
    subprocess.run(["git", "-c", "core.sharedRepository=0", "init", "--bare", str(bare)],
                   check=True, capture_output=True, umask=0o077)
    remote = f"https://github.com/{owner}/{repository}.git"
    git(bare, "fetch", "--depth=1", "--no-tags", remote, base, merge_base,
        f"refs/pull/{number}/head:refs/review/head")
    if git(bare, "rev-parse", "refs/review/head").decode().strip() != head:
        raise ReviewRefused('pr_head_changed', "PR head changed while preparing; no assessment started")
    try:
        policy = review_policy.load_policy(bare, base, git)
    except Exception:
        raise ReviewRefused('repository_policy_invalid', 'Invalid target-branch review policy') from None
    paths = git(bare, "diff", "--no-renames", "--name-only", "-z", merge_base, head).decode().split("\0")
    paths = [path for path in paths if path]
    embedded = [path for path in paths if not is_generated_file(path)]
    excluded = [path for path in paths if is_generated_file(path)]
    files = [{"path": path, "base": read_blob(bare, merge_base, path),
              "head": read_blob(bare, head, path)} for path in embedded]
    tree = set(filter(None, git(bare, "ls-tree", "-r", "--name-only", "-z", head).decode().split("\0")))
    for path in context:
        if path not in tree:
            raise ValueError("Context must be an exact tracked HEAD path: " + path)
    head_blob = functools.cache(lambda path: read_blob(bare, head, path))

    def head_text(path):
        return (head_blob(path) or {}).get("content")

    reasons = {path: "explicitly selected context" for path in context}
    for path in sorted(imported_context(files, tree)):
        reasons.setdefault(path, "one-hop Python import of a changed file")
    omitted = {}
    for label, lookup in (("Robot Framework", robot_context), ("Go", go_package_context)):
        kept, dropped = budgeted(lookup(files, tree, head_text), head_text, label)
        for path, reason in kept.items():
            reasons.setdefault(path, reason)
        omitted.update(dropped)
    extra = sorted(set(reasons) - set(paths))
    omitted = {path: reason for path, reason in sorted(omitted.items()) if path not in reasons}
    packet = {"visibility": visibility(info), "task": "pr-review", "url": url, "title": info["title"],
              "author_description": info.get("body") or "", "base_sha": base,
              "merge_base_sha": merge_base, "head_sha": head, "files": files,
              "excluded_files": [{"path": path, "reason": "generated lockfile; diff only"}
                                 for path in excluded],
              "context": [{"path": path, "reason": reasons[path], "head": head_blob(path)} for path in extra],
              "omitted_context": [{"path": path, "reason": reason} for path, reason in omitted.items()],
              "diff": git(bare, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                          "--no-color", merge_base, head).decode("utf-8", errors="replace")}
    packet['base_ref'] = info.get('base', {}).get('ref', '')
    packet['repository_policy'] = policy
    packet['policy_rules'] = review_policy.rules(policy, packet['base_ref'])
    packet['maintainer_checks'] = []
    if policy['present'] or include_maintenance or policy['config']['additional_roles']:
        packet['maintainer_checks'] = review_policy.collect_checks(
            bare, policy, packet['base_ref'], f'repos/{owner}/{repository}/pulls/{number}',
            remote, lambda path: github(path, max_bytes=512*1024), git, head)
    encoded = json.dumps(packet, ensure_ascii=False, indent=2).encode()
    if len(encoded) > max_bytes:
        raise ReviewRefused('packet_too_large',
                            f"Packet is {len(encoded)} bytes; limit {max_bytes}. Increase explicitly; nothing truncated")
    write_private(out / "packet.json", encoded)
    write_private(out / "metadata.json", json.dumps({"url": url, "head": head, "base": base,
        "merge_base": merge_base, "packet_sha256": hashlib.sha256(encoded).hexdigest(),
        "changed_files": paths, "excluded_files": excluded, "context_files": extra,
        "omitted_context": list(omitted)}, indent=2))
    return packet


def policy_metadata(url, info):
    owner, repository, _ = parse_url(url)
    base = info['base']['sha']
    if not SHA.fullmatch(base):
        raise ValueError('Invalid policy revision')
    return review_policy.load_policy_metadata(f'{owner}/{repository}', base,
                                              lambda path: github(path, max_bytes=512*1024))


def recheck_policy(url, repo, info):
    owner, repository, _ = parse_url(url)
    base = info['base']['sha']
    if not SHA.fullmatch(base):
        raise ValueError('Invalid policy revision')
    git(repo, 'fetch', '--depth=1', '--no-tags', f'https://github.com/{owner}/{repository}.git', base)
    return review_policy.load_policy(repo, base, git)
