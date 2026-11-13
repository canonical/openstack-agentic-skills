# Local inference

The runner supports an OpenAI-compatible service through OpenCode 2.0.21.
It does not install serving frameworks or model weights. Start the service
separately and use `config/local.example.json` as a starting point. Match the
configured model ID to the service's advertised model ID and set context/output
limits appropriate to the server. Begin with one role to bound GPU load.

```sh
uv run --frozen python tools/review_runner.py review-bug \
  --packet /absolute/path/to/packet.json --roles developer \
  --model granite-local --config config/local.example.json --out runs/local-review
```

For PRs, select the local registry with `review-pr --config PATH`; that registry
must map the selected roles to local model aliases.

## Endpoint configuration

Local entries use the reserved `local` provider and an explicit `local_base_url`.
The endpoint requires HTTP, a literal IP, an explicit nonzero port and `/v1`.
Loopback is accepted by default. For a remote service, prefer an SSH tunnel to
loopback. A private RFC1918 address requires an exact `trusted_lan_hosts` entry
in the model settings. DNS names, public addresses, credentials and query
strings are rejected. Plain HTTP provides no encryption or server identity
verification; use a LAN endpoint only on an explicitly trusted network.

Local models omit hosted routing and `reasoning.effort` request fields. Optional
`enable_thinking` is forwarded as `chat_template_kwargs.enable_thinking`; configure
it according to the serving model's supported request format.

## Provider boundary

The runner creates private XDG configuration, data, cache and state directories,
drops inherited credentials, proxies and OpenCode overrides, and disables model
catalog fetching and automatic updates. It explicitly selects the local model
and denies other providers using OpenCode 2.0.21's `experimental.policies`.
Before submitting evidence, it checks the active provider/model registry against
the configured endpoint and model. An ineffective policy fails the attempt.

Routing evidence is retained in `routing.json`. An unavailable endpoint fails
without hosted fallback. OpenCode may retry that endpoint until the configured
timeout; the runner does not repair responses or choose another model.

These are application controls, not an OS egress sandbox. The inference service
must itself serve the intended model. Recheck provider discovery and failure
behavior when changing OpenCode versions; an ignored policy is not enforcement.
A mechanically valid response does not establish safe or correct judgment.
