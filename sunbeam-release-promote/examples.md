# Example trigger prompts

Positive:
- "Promote caracal from edge to beta."
- "Run sunbeam-release promote --source edge --release caracal."
- "/release edge caracal"
- "sunbeam-release promote is failing with a charmcraft error, can you fix it and run it?"

Near-miss / should not trigger:
- "What does sunbeam-release's promote command do?" (explaining the tool,
  not running a promotion — read the code instead)
- "Release notes for caracal" (changelog/release-notes task, unrelated to
  Charmhub/Snap Store channel promotion)

Edge case:
- "Promote caracal edge to beta, I already ran dry-run myself and it's
  clean, just do the real thing." — still confirm the source/release and
  get explicit go-ahead before running the non-dry-run command; do not skip
  step 4's confirmation just because the user says the dry run was already
  checked.
