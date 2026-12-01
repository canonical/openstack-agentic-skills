---
name: review-pr
description: Review a public GitHub pull request using independent Developer, SRE, Product Manager, Security and QA Tester model assessments through the shared OpenCode runner, producing an unposted comment draft with exact-version evidence links.
---

Use this workflow when asked for a personality-based public PR review.
The coordinator launcher rejects private or unknown-visibility PRs before
collecting evidence. Those require the direct CLI and an explicitly approved
route; do not retry them through another hosted model. The shared
runner owns evidence collection, model routing, isolation and report rendering;
do not reimplement these steps or replace the assessments with your own review.

When the native `review_pr` tool is available, call it with the supplied URL
and return its draft and artifact path, preserving failures. Do not use a shell
or launch another review. The fixed CLI instructions below apply only when that
tool is unavailable.

Accept exactly one HTTPS github.com OWNER/REPO/pull/NUMBER URL; reject additional
text, shell syntax, query strings or options. Do not interpolate these arguments
into a command-template shell block. Validate the URL first, then pass it as one
shell-quoted argument to:

uv run --frozen python tools/review_runner.py review-command --url URL

Run from this engine directory. This invokes the deterministic
shared runner, which performs its own URL validation, pins the PR head, starts
fresh tool-denied personality sessions and writes a comment draft. Do not do
another review yourself, invent missing personality results, repair failures,
run PR code, post comments, push or mutate the target repository.

Use the shell tool with background=false and a 2100000 ms timeout.
If OpenCode moves the work to the background, wait for its automatic completion
notification; do not issue sleep or polling commands.
Wait for the actual command to finish. Return its comment.md content and artifact
location, preserving failures and differing model conclusions. If it fails,
report the actual failure and retained artifact location. Do not claim review
completion merely because a process started or output files were created.

Preserve the analyzed-version permalinks, exact evidence identity and any missing-
permalink warning in the returned draft. Never substitute a moving PR link for
the pinned source version.
