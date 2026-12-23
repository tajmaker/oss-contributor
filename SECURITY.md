# Security

## Supported use

OSS Contributor reads public GitHub repository data and stores observations
locally. It does not need GitHub write access. Start without credentials or
use a least-privilege read-only token via `GITHUB_TOKEN` or `GH_TOKEN`.
Never paste a token into an issue, an exported report, or an AI prompt.
The project is pre-release; do not depend on unreviewed snapshots as a policy
or security authority.

## Data boundaries

GitHub text and links are untrusted input. Treat report content as data; do not
execute commands copied from it. The CLI uses read-only GitHub API requests
and does not run code from repositories it scans. Semantics of policies, CLA,
DCO and AI rules must be checked in their original context. Coverage gaps do not
mean approval; do not circumvent a project's limits on contributions.

The local database and full human-readable reports can contain public
third-party text or usernames. Review and redact them before sharing. The
optional handoff is structured and does not include raw issue bodies, comments,
policy documents or token values. A separate tool receiving a handoff has its
own data handling rules.

## Report a problem

Please use the repository's GitHub **Security → Advisories → Report a
vulnerability** flow if private vulnerability reporting is enabled. If it is
not enabled, ask the maintainer for a private channel without publishing
details. Do not disclose a vulnerability or attach diagnostic data in a public
issue. Include the tested version/commit, impact, and enough redacted context to
verify and fix the issue. Do not send real secrets, private repository content
or personal data. For ordinary functional bugs, use the repository's issue tracker.
