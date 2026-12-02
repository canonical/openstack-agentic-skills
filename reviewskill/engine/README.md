# Personality review engine

Runs independent Developer, SRE, Product Manager, Security and QA Tester
assessments of pinned GitHub PR evidence or supplied bug packets.

All PR targets automatically add Maintainer. Targets matching `stable/*`
also receive central backport rules. Repositories can override defaults and add requirements through [repository policy](docs/repository-policy.md).
The same guide covers adding a personality and inspecting clean/adapted
backports without a model call.

## Run

Requirements: uv, Python 3.12+, Git and OpenCode. Linux integration was exercised
with OpenCode 2.0.21 and 2.4.2. Hosted models require provider authentication.
Private repositories require both GitHub API credentials and Git access.

From this engine directory:

```sh
uv sync --frozen
uv run --frozen python tools/review_runner.py review-pr --url https://github.com/OWNER/REPO/pull/NUMBER
uv run --frozen python tools/review_runner.py review-bug --packet examples/bug-packet.json
```

Use `--roles developer` for one perspective, `--config PATH` for another explicit
model registry and `--out PATH` for a new artifact directory outside the target
repository. For a read-only installation, set `UV_PROJECT_ENVIRONMENT` to a cache
directory outside the installed engine. Model assignments in `config/review.json`
are defaults, not model-quality qualifications.

Each run retains `comment.md`, role assessments, raw evidence, payloads, session
exports and results with owner-only POSIX permissions. Private hosted PR
assessments use isolated OpenCode data directories; only their OpenRouter
authentication is copied into the temporary owner-only sandbox. Unrelated
credentials and OpenCode overrides are excluded. Only OpenRouter may be active.
Inherited proxy overrides cause a refusal rather than silently bypassing an
existing transport policy; approve a transport explicitly before changing them. A changed or uncheckable
PR head marks the draft stale and returns nonzero. Failed attempts remain visible.
Nothing is posted; target code/tests are not executed and assessment tools are
denied. A mechanically valid response does not establish factual judgment or
live behavior. The renderer preserves conclusions without voting on approval.

## Private PR routing

Private or unknown-visibility PRs fail before cloning PR source or collecting
the diff unless every selected assessment uses a local model or an explicitly
approved hosted route. For policy-selected roles, preflight reads only the
pinned target policy and governing rule documents through GitHub metadata APIs
(with bounded directory and blob reads), then checks their model routes. The
collected policy must match this preflight before inference.
Local endpoint and active-provider checks still apply. Hosted approval currently
supports OpenRouter routes only and requires all of these per-model settings:

```json
{
  "private_pr_approved": true,
  "provider_routing": {
    "only": ["operator-approved-provider"],
    "allow_fallbacks": false,
    "require_parameters": true,
    "zdr": true
  }
}
```

Set these in an operator-owned config passed to the direct `review-pr --config`
CLI only after approving that exact model/provider route. The approval flag is
an operator assertion. Before submitting evidence, the runner checks the active
model registry for the approved model, official OpenRouter endpoint and identical
routing body. This checks application configuration, not contractual compliance
or organizational authorization. See the [OpenRouter routing documentation](https://openrouter.ai/docs/guides/routing/provider-selection). Provider/account logging settings
also need operator review. The native command checks public visibility before starting its coordinator.
The coordinator wrappers support public PRs only,
so private results cannot be returned through their hosted coordinator model.
Do not relay private results into another unapproved assistant or publish them.

## Install and maintain

- [Native OpenCode plugin](docs/plugin.md): build and install the optional package.
- [File-based installation](docs/opencode-installation.md): install the command,
  coordinator and skill without editing the main OpenCode configuration.
- [Local inference](docs/local-inference.md): explicit endpoints without hosted fallback.

Choose one installer to avoid conflicting resources. Direct CLI use needs neither
installer nor npm dependencies. After changing the registry or canonical OpenCode
skill, regenerate resources with `uv run --frozen python tools/configure_opencode.py`
and `npm run build`.

Repository tests and benchmark/evaluation assets live outside this installed
skill, in `tests/reviewskill/` and `evaluations/reviewskill/`. The evaluation suite
uses this engine; it does not maintain a second runner. Bundled case IDs require
`--cases-root /absolute/path/to/evaluations/reviewskill/cases/pilot` alongside
`--case BT006`. Standalone installations can use supplied `--packet` files.
