# Native OpenCode plugin (unpublished)

`opencode-review-personalities` provides `/review-pr`, the `review_pr` tool,
`review-coordinator` agent and `review-pr` skill through OpenCode's native plugin
API. It reuses the Python runner, model registry, task schemas and personality
files. Plugin resources are generated from the same canonical skill and
coordinator used by the standalone file installer.

## Requirements

Tested on Linux with OpenCode 2.0.21 and 2.4.2, uv, Python 3.12+ and authenticated
OpenRouter.
The evaluation development SDK is pinned to 2.0.25; it is not a runtime dependency. The native
export is the SDK's plain `{ id, setup }` contract. There are no runtime npm
dependencies, install scripts, GUI components or changes to provider credentials.
Other OpenCode versions and operating systems have not been verified.

`package.json` deliberately retains `private: true`: publication is blocked until
explicit approval. The package name/version are local packaging identifiers, not
a claim that this package is available from the public npm registry.

## Build and load the package locally

From the source checkout:

```sh
uv sync --frozen
npm run build
npm run test:plugin
npm pack --ignore-scripts --pack-destination /tmp
```

Extract that tarball into a stable directory and configure the extracted **package
directory**, not its entrypoint file, as a plugin:

```json
{
  "plugins": ["/absolute/path/to/extracted/package"]
}
```

Use your existing OpenCode JSON/JSONC config and preserve other settings. Then use
`/review-pr https://github.com/OWNER/REPO/pull/NUMBER` or ask an agent to use the
`@review-pr` skill. Once explicitly approved and published, native registry
installation would be `opencode plugin add opencode-review-personalities@VERSION`.
That public registry command is not available for this unpublished artifact.

The Python/uv runtime is still required. Plugin loading only registers resources;
the first actual review may install the locked Python dependencies into the uv
environment. No Python environment is created merely by loading the plugin.

## Behavior and boundaries

The coordinator wrappers accept public PRs only. Use the direct CLI with an
explicitly approved route for private PRs; see [private routing](../README.md#private-pr-routing).
The coordinator can use only the review tool and its skill. The tool validates
one public GitHub PR URL and invokes `uv` with a fixed argument array, with no
shell interpolation. The existing runner pins PR evidence, runs isolated
personality assessments and writes the comment draft with exact-version links.
It does not run target PR code or post comments. A partial/failed assessment
remains visible, and nonzero runner status is preserved in tool metadata.
The final `comment.md` artifact is authoritative; coordinator prose is not a
second review or semantic grade.

Python environments live under `${XDG_CACHE_HOME:-~/.cache}/review-personalities`,
keyed by the uv lock hash. Review artifacts live under
`${XDG_DATA_HOME:-~/.local/share}/review-personalities/runs`; `REVIEW_RUNS_DIR`
overrides this. These writes do not require modifying the installed package.
Interrupts and deadlines request cooperative CLI cancellation and clean up the
isolated OpenCode process groups, with a bounded hard-stop fallback.

The npm allowlist excludes the repository evaluation suite and tests. The plugin
has no npm dependencies; optional benchmark dependencies and their lockfile live
under `evaluations/reviewskill/`. Runtime provenance records the Python lockfile,
package metadata, prompts and runtime source hashes.

## Migration from the file installer

Do not keep an old file-installed `/review-pr` and `review-coordinator` alongside
the plugin unless intentionally overriding its resources. Project/global file
configuration can override native plugin resources. Use the standalone
installer's safe `uninstall` command for owned resources before enabling the
plugin; user-edited resources cause a refusal rather than being overwritten.

The standalone installer remains supported for environments that prefer files.
Both entry points continue to use the same skill and review implementation.

## Reproduce installation testing without publishing

```sh
uv run --frozen python tools/verify_plugin.py --tarball /tmp/opencode-review-personalities-0.1.0.tgz --out runs/plugin-install-check
```

This starts a GET-only loopback registry for the tarball, installs it with the
real `opencode plugin add NAME@VERSION` command using isolated config/cache paths,
and checks resource discovery and installed bytes against the tarball. It never
publishes to npm or changes the user's real plugin configuration. Add
`--review-url URL` to exercise the native command and actual model calls. This can
incur model charges; artifacts and first-attempt failures are retained.

Official contracts: [plugin packaging](https://dev.opencode.ai/v2/docs/plugins/)
and [native server plugin API](https://dev.opencode.ai/v2/docs/build/plugins/server).
