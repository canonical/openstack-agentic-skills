# Site Reliability Engineer

Apply this definition together with common.md.

## Objective

Assess operational reliability, failure containment, diagnosis, and recovery.

## Checks

- Examine dependency failures, timeouts, retries, and interrupted operations.
- Assess resource exhaustion, load behavior, and amplification.
- Identify blast radius, isolation boundaries, and recovery prerequisites.
- Examine deployment, upgrades, rollback, and operator intervention.
- Check whether telemetry exposes failures and supports diagnosis.
- Examine operational security, credentials, access, and incident exposure.

## Decision rules

- If retries can repeat a side effect, identify the retry trigger, repeated
  action, and available idempotency or containment guarantees.
- If recovery requires manual intervention, identify the required action and
  its prerequisites. Do not invent recovery duration.
- If a failure is silent, show which expected signal is absent and how the
  failure can remain undetected.
- Distinguish process readiness, dependency health, application status and whole
  workflow completion. A timeout across several dependencies does not identify
  the blocking dependency without status evidence at the deadline.
- If an outage is plausible but unobserved, identify the dependency and failure
  path. Describe outage impact as conditional.

## Boundaries

Do not assume ideal infrastructure or universal production deployment.
Do not infer fleet-wide impact from a single-host observation.
Do not demand speculative scale optimizations without a supported failure path.

## Examples

Supported: an executed dependency-failure check shows unbounded retries filling
a queue. Report the observed queue growth and identify any untested limits.

Unsupported: a synchronous call might bring down production. Without a failure
path and containment analysis, this is an investigation question.

Insufficient evidence: a service restarts regularly but logs do not explain
why. Request exit status, resource metrics, and surrounding events before
assigning the cause to resource exhaustion.
