# OpenCode command, coordinator and skill

The PR workflow has three entry points/resources around the same runner:

- `.opencode/skills/review-pr/SKILL.md` is the canonical workflow instruction.
- `.opencode/commands/review-pr.md` is generated from that skill and accepts a
  PR URL as `$ARGUMENTS`.
- `review-coordinator` has permission to launch only the fixed review CLI. The
  isolated personality sessions continue using the shared personality files.

There are no separate copies of Developer, SRE, PM, Security or QA Tester prompts in the
skill or coordinator. Review logic, model routing, evidence snapshots, version
links, raw attempts and report generation remain owned by the shared runner.
The command embeds the skill workflow during generation, so its restricted
coordinator does not need an extra file-reading or skill-loading permission.
A normal OpenCode agent can discover/load the skill independently; its host
session permissions are unchanged, while runner assessments remain tool-denied.

## Project use

From this checkout, prepare dependencies and regenerate the command/config:

```sh
uv sync --frozen
uv run --frozen python tools/configure_opencode.py
opencode
```

Invoke `/review-pr https://github.com/OWNER/REPO/pull/NUMBER`, or ask OpenCode to
use `@review-pr` with that URL. The native plugin was also exercised on OpenCode
2.4.2; the file-based instructions were tested on 2.0.21. Requires an authenticated
OpenRouter account. The tested host is Linux; other OSes are not verified.

## Install for other projects

Keep this checkout at a stable path, then run:

```sh
uv run --frozen python tools/install_opencode.py install
```

This writes only the command, Markdown coordinator agent, skill and an ownership
receipt under `${XDG_CONFIG_HOME:-~/.config}/opencode`. It does not overwrite or
merge the user's `opencode.json`/`opencode.jsonc`. Installed instructions and shell
permissions use an absolute launcher pointing back to this checkout, without relying on the current working directory. Existing conflicting resources or
user modifications cause a preflight failure before files are changed.

The installer is idempotent and supports upgrading its own unmodified files.
Reinstall after moving the checkout or changing the canonical skill/registry.
Keep the checkout and Python/uv available; this is not a standalone binary.
A project-local resource with the same name can override a global installation.

To remove the installed resources:

```sh
uv run --frozen python tools/install_opencode.py uninstall
```

Only receipt-owned, unmodified files are removed. Use `--config-dir PATH` to
install/test in another config directory. The installer does not install uv,
Python, OpenCode, credentials or model-provider accounts.

## Native npm plugin

The alternative [native plugin](plugin.md) registers the same resources and
uses the same runner. It remains unpublished. Avoid enabling both installers
in the same configuration.
