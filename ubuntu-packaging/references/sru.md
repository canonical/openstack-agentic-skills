# Stable release updates

Confirm package, affected series, exact baseline/candidate versions, target pocket, and intended fix. Use explicit release refs. Check current Ubuntu SRU requirements and any package-specific exception rather than treating an older example as policy.

Keep the change focused and explain why it belongs in a stable release. Check development-release status and other affected releases under current policy; do not silently expand the implementation to them.

Draft reviewer-relevant sections using the current SRU template: Impact, Test Plan, Where problems could occur, and Other Info when applicable. Include reproducible commands, observable expected behavior, and risks tied to affected code paths. Do not claim tests that have not run. Keep local SRU notes outside package source unless the repository explicitly tracks them; preserve their contents when relocating.

## Verification

Use the published candidate from the intended pocket for archive SRU verification. A locally built or PPA candidate can provide preparation evidence but is not evidence that the archive candidate was verified.

Establish baseline behavior where practical, install the exact candidate, execute the test plan and relevant regression checks, and record OS, architecture, installed versions, output, service state, and result. Verify effective runtime configuration and candidate provenance. Identify unavailable baseline reproduction or other gaps explicitly.

Produce concise paste-ready comments when asked for text. Posting comments or changing verification tags requires explicit authorization. A successful source upload, build, or publication does not establish successful SRU verification or release to updates.

## Sources

- [SRU requirements](https://ubuntu.com/project/docs/SRU/reference/requirements/)
- [SRU verification](https://ubuntu.com/project/docs/SRU/reference/sru-verification/)
- [Package-specific notes](https://ubuntu.com/project/docs/SRU/reference/package-specific/)
