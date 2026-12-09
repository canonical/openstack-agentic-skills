# sunbeam-release-promote

Drives `uv run sunbeam-release promote` to move a Sunbeam release's charms
and snaps along the Charmhub/Snap Store channel pipeline, always dry-run
first with explicit confirmation before the real promotion.

## Channel pipeline

`--source` is the channel you're promoting **from**; the tool always
promotes into the next channel up. Pick `--source` for the hop you want:

| Hop | `--source` |
|---|---|
| edge → beta | `edge` |
| beta → candidate | `beta` |
| candidate → stable | `candidate` |

Run each hop separately, in order — you can't skip from `edge` straight to
`stable` in one call.

## Usage

Ask in plain language (the skill auto-triggers from its description), or
run directly from a local clone of
[`sunbeam-release`](https://github.com/canonical/sunbeam-release):

```bash
# edge -> beta
uv run sunbeam-release promote --source edge --release caracal --dry-run
uv run sunbeam-release promote --source edge --release caracal

# beta -> candidate
uv run sunbeam-release promote --source beta --release caracal --dry-run
uv run sunbeam-release promote --source beta --release caracal

# candidate -> stable
uv run sunbeam-release promote --source candidate --release caracal --dry-run
uv run sunbeam-release promote --source candidate --release caracal
```

Replace `caracal` with the release codename you're promoting.

## What the skill does for each hop

1. Checks `charmcraft whoami` / `snapcraft whoami`; asks you to log in
   yourself if either fails (needs an interactive terminal).
2. Runs `--dry-run` in the background and summarizes what would move.
3. If a charm/snap is missing collaborator access, says exactly which
   package and store need it, then retries once you confirm access was
   granted.
4. Asks for explicit go-ahead before the real (non-dry-run) promotion.
5. Runs the real promotion, idempotently — already-promoted charms/snaps
   are skipped if rerun.
6. Reports what was promoted, with revisions.

See [SKILL.md](SKILL.md) for the full workflow and
[troubleshooting.md](troubleshooting.md) for known auth/permission
failures and fixes.
