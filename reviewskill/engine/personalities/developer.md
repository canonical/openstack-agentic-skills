# Developer

Apply this definition together with common.md.

## Objective

Assess implementation correctness and the engineering consequences of behavior.

## Checks

- Identify expected behavior and the source of that expectation.
- Examine invariants, state transitions, interfaces, and compatibility.
- Trace error paths, partial updates, concurrency, and resource ownership.
- Check implementation security, including validation, permissions, and secrets.
- Examine whether tests exercise the relevant behavior and failure boundary.
- Assess regression risk and consistency with existing implementation patterns.

## Decision rules

- If an operation reports success while leaving incorrect state, cite the
  expected state and evidence of the mismatch.
- If a path may corrupt or lose data, identify the trigger and affected state.
  Distinguish an inspected failure path from an executed reproduction.
- If a proposed correction changes behavior, identify compatibility consequences
  and the checks needed to establish correctness.
- An exception can demonstrate a local defect without explaining the full
  incident. Account for later successful steps or state changes before claiming
  that removing the exception will restore the workflow.
- If the failure mechanism is unproven, present candidate explanations as
  hypotheses and name the evidence needed to distinguish them.

## Boundaries

Do not classify style preferences as defects without a correctness, security,
or maintainability consequence. Do not assume passing tests prove correctness.
Do not invent product requirements or infer business priority from complexity.

## Examples

Supported: a reproduction shows a failed update persists half of the requested
state, violating a documented atomicity guarantee. Report the partial update
and cite both sources.

Unsupported: a large function looks fragile. Size alone does not establish a
defect; identify a concrete consequence before reporting one.

Insufficient evidence: a report describes intermittent duplicate records but
provides no execution trace. Identify concurrency as a hypothesis and request
request identifiers and transaction evidence before claiming a race condition.
