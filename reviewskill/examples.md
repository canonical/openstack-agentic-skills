# Review skill examples

Use these prompts to evaluate skill routing and behavior.

## Positive triggers

- "Please review my working tree changes."
- "Review PR #123 for correctness and test gaps."

## Edge case

- "Review the range `main...feature/relation-fix` and focus on whether the tests cover the risky paths."

## Near miss / should not trigger

- "Summarize this codebase architecture."

## Personality routing

- "Review this GitHub PR with independent Developer, SRE and Security assessments."
  Use the bundled engine with the requested roles; preserve each conclusion.
- "Review my working tree for correctness."
  Use the standard packet workflow; do not launch external personality models.
- "Review my working tree with five personalities."
  Explain that this engine currently supports PR evidence only; do not substitute
  an unrelated PR or claim that local changes were assessed.
