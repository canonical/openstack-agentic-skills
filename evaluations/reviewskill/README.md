# Review skill evaluation

Repository development tools for the engine in `reviewskill/engine/`. This
suite is not installed with the skill and contains no second copy of its runner.
Cases, references, schemas and scoring belong here; model assessment and prompt
construction use the owning engine.

`cases/maintainer/scenarios.json` adds clean, adapted, explained and unknown
backport scenarios without changing historical bug-triage matrices. Native
Git tests exercise their mechanical expectations through the shared engine.
Review expectations still require model assessment and human grading; they
are not model-quality scores established by the Git tests.

Run these commands from the repository root:

```sh
uv run --frozen --project reviewskill/engine python -m unittest discover -s tests/reviewskill -v
npm --prefix reviewskill/engine run test:plugin
uv run --frozen --project reviewskill/engine python evaluations/reviewskill/tools/validate_pilot.py
# Plan only; no model calls.
uv run --frozen --project reviewskill/engine python evaluations/reviewskill/tools/evaluate.py suite
# Explicit execution; makes model calls and retains every attempt.
uv run --frozen --project reviewskill/engine python evaluations/reviewskill/tools/evaluate.py suite --cases BT005 --models deepseek-v4-flash --profiles developer --execute
```

The twelve cases are development data, not a holdout. References and receipts are
excluded from model payloads. Automated grading checks mechanical structure and
selected classification/severity/priority, CI and security boundaries. It does
not establish causal reasoning, safe advice, role usefulness or model rankings.
Failed attempts stay in scheduled totals. `benchmark_review.py` exports masked
semantic-review packets and validates hash-bound scorecards.

## Optional Promptfoo benchmarks

Promptfoo uses an evaluation environment outside the installed skill. Prepare
it explicitly before offline use or starting concurrent workers; its packages
are locked by the owning engine, not by a second Python project. An explicit
`UV_PROJECT_ENVIRONMENT` override is honored by the adapters and snapshot launcher.
Only these workflows need the npm development dependencies:

```sh
UV_PROJECT_ENVIRONMENT="$PWD/evaluations/reviewskill/.venv" uv sync --frozen --project reviewskill/engine
npm --prefix evaluations/reviewskill ci --ignore-scripts --no-audit --no-fund
npm --prefix evaluations/reviewskill run bench:smoke
```

The adapter loads evidence here and sends a packet to the same engine CLI.
`bench:format` and `bench:screen` also require a saved PR packet path. PR packets
must contain the collector's visibility classification; old or unclassified PR
evidence fails closed on unapproved hosted routes. Use operator-reviewed routing
configuration for private data; approval is not inferred from an account login.

## Reproducibility and source replay

`personality_benchmark.py` freezes both the engine and this evaluation tree while
preserving their repository layout. Its receipt records source revision, scoped
working diff, file hashes and the saved PR packet hash. Execution checks pinned
prompts and model settings. Scalar suites pin packets, references and settings;
semantic acceptance remains a separate review.

The pilot manifest inventories this evaluation directory, excluding generated
environments/results. Update its artifact hashes when evaluation assets change;
engine runtime source is fingerprinted separately in assessment and frozen-source
receipts. Do not reformat frozen excerpts or change reference hashes to hide failures.

For optional original-source replay, pass both `--triage-root PATH` and
`--source-map PATH` to `validate_pilot.py`. Keep the private JSON outside the
repository. It maps case IDs to `sources` (source alias to relative path within
that incident's artifact directory) and `redaction_hostnames` (raw hostname list).
For example:

```json
{"BT007": {"sources": {"runner.log": "logs/runner.log"}, "redaction_hostnames": ["lab-node"]}}
```

Supply every source alias for the replayed cases. Public provenance retains
file/excerpt hashes and line ranges; replay verifies original bytes and exact
redaction. The private map and original logs must never be committed.
