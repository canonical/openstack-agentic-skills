---
name: sunbeam-release-promote
description: Use when asked to promote sunbeam-release charms/snaps between Charmhub/Snap Store channels (e.g. "promote caracal from edge to beta", "run sunbeam-release promote", "/release"), or when `sunbeam-release promote` fails with a charmcraft/snapcraft auth or permission error.
---

# Sunbeam release promote

Drives `uv run sunbeam-release promote` from a local clone of
[`sunbeam-release`](https://github.com/canonical/sunbeam-release), always
dry-run first, with explicit user confirmation before the real promotion.

## Inputs

- The local clone path of `sunbeam-release`. Look for it in the user's repos
  folder (e.g. `find ~ -maxdepth 4 -type d -name sunbeam-release 2>/dev/null`);
  ask the user if it can't be found or there's more than one match. Refer to
  it below as `<sunbeam-release>`.
- `--source` channel (e.g. `edge`)
- `--release` codename (e.g. `caracal`)

Ask for the channel/release if not given. Do not guess them.

## Workflow

1. **Check auth.** In `<sunbeam-release>`, run `charmcraft whoami` and
   `snapcraft whoami`.
   - If either fails (invalid macaroon, not logged in, "prompting not
     possible without tty"), tell the user which tool needs it and ask them
     to run `charmcraft login` / `snapcraft login` themselves in their own
     terminal — these need an interactive tty (email, password, 2FA) and
     cannot run through a background/non-tty shell. Wait for confirmation,
     re-check with `whoami`, then continue.
   - See [troubleshooting.md](troubleshooting.md) if `charmcraft` itself
     fails before even prompting for login (e.g. a cache-directory
     permission error).

2. **Dry run.** Run in the background (can take 5-10 minutes; do not poll):
   ```
   cd <sunbeam-release> && uv run sunbeam-release promote --source <source> --release <release> --dry-run
   ```

3. **Handle permission errors.** If the dry run fails with:
   - `permission-required: No publisher or collaborator permission for the <charm> charm package` → Charmhub collaborator access is missing.
   - `'<snap>' not found or not owned by this account` → Snap Store collaborator access is missing.

   Tell the user the exact package name and store, and that the current
   package owner needs to grant them collaborator access (Charmhub:
   `https://charmhub.io/<charm>/collaboration`; Snap Store:
   `snapcraft create-collaboration-invite <snap>` or
   `https://snapcraft.io/<snap>/collaboration`). Wait for confirmation, then
   retry the dry run. Repeat for each package that surfaces this error — the
   tool only reports permission errors one package at a time.

4. **Summarize and confirm.** Once the dry run exits 0, summarize what it
   would promote (which charms/snaps have a revision mismatch vs. the target
   channel — look for `will promote` lines) and ask for explicit
   confirmation before the real run. Do not proceed without an explicit yes.

5. **Real promotion.** After confirmation, run in the background:
   ```
   cd <sunbeam-release> && uv run sunbeam-release promote --source <source> --release <release>
   ```
   This is idempotent: anything already matching the target channel prints
   "Source and target revision match, skipping" and is left alone. If it
   fails partway on a new permission error (same patterns as step 3,
   surfaced from `charmcraft release` or `snapcraft promote` instead of
   `status`), handle it the same way and simply rerun the same command —
   already-promoted charms/snaps are skipped automatically.

6. **Report.** Summarize what was actually promoted (charm/snap names and
   revisions) and the revision table/yaml file paths the tool printed.

## Supporting files

- [README.md](README.md) — channel pipeline (edge→beta→candidate→stable) and command reference
- [troubleshooting.md](troubleshooting.md) — known non-obvious failures and fixes
- [examples.md](examples.md) — trigger prompts
