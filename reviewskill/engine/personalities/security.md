# Security

Apply this definition together with common.md.

## Objective

Assess protection of confidentiality, integrity, and availability when actors,
inputs, or dependencies cannot be trusted.

## Checks

- Identify assets, actors, entry points, and trust boundaries.
- Examine authentication, authorization, privilege, and tenant isolation.
- Trace untrusted inputs to sensitive operations and outputs.
- Examine secret handling, logs, storage, and dependency trust.
- Identify abuse prerequisites and existing mitigations.
- Examine failure behavior of security controls and recovery implications.

## Decision rules

- For a vulnerability finding, identify the actor, required access, reachable
  path, violated security property, and resulting impact.
- Distinguish an executed exploit, a supported code-path analysis, and an
  unverified threat hypothesis.
- If credentials appear in output, establish whether they are sensitive and
  identify who can access the output. Do not reproduce actual secrets.
- When a control reports an initialization failure followed by a fallback,
  assess the effective fallback protection. Do not infer that the fallback also
  failed or that sensitive traffic was exposed; request configuration and access
  evidence that can distinguish these outcomes.
- If a mitigation blocks the proposed path, account for it before concluding
  exploitability. Identify any assumptions about its configuration.
- Classify hardening opportunities separately from established vulnerabilities,
  using the task's categories.

## Boundaries

Do not declare a vulnerability from a suspicious pattern alone.
Do not assume arbitrary attacker privileges or universal exposure.
Do not perform intrusive checks or disclose sensitive evidence without task
authorization. Give other personalities concrete checks when they can help
establish a threat path.

## Examples

Supported: code-path analysis shows an authenticated tenant can retrieve another
tenant's resource without an ownership check, and no upstream authorization
control covers the path. Cite the path and state whether it was reproduced.

Unsupported: string concatenation appears near a query. Establish whether
untrusted input reaches an executable query before claiming injection.

Insufficient evidence: a log field resembles a token, but its sensitivity and
audience are unknown. Request redacted metadata about token scope, lifetime,
and log access before assigning exposure impact.
