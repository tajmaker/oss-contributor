# Changelog

## Unreleased

### Changed

- **Scan compatibility:** `scan` requires at least one explicit `--repo OWNER/REPO`.
  It no longer scans a predefined list when no repositories are selected.
- **Handoff compatibility:** `prepare` now requires `--policy-reviewed`,
  `--policy-revision` and `--availability-revision`. When the record says
  `check discussion`, it also requires `--availability-reviewed`. Review the
  actual project rules and issue, then use the revisions from a fresh
  `analyze`. Earlier invocations and previously copied confirmations do not
  carry forward. No output packet is created for a hard blocker or stale review.
- The SQLite table format is unchanged. Existing observations can still be
  read; older records lack an activity revision, and older policy digests
  should not be reused. Run `analyze` to refresh a record before preparing.
  The JSON handoff includes an additional `availability_revision` field.
- Resource limits now include an 8 MiB cap on a streamed API response.
  Unsupported content encodings and oversized replies are rejected instead of
  being read in full. Shortlist display retains only the top requested items;
  export still includes the full cached ranking.
- Policy discovery considers an owner's public default contribution guide
  when appropriate, records incomplete coverage, and keeps a readable trail
  to the policy sources. These are signals for human review, not permission.

- Local file output no longer exposes a partial destination on write failure.
  Publication uses an atomic no-replace hard link on supported filesystems;
  unsupported filesystems fail safely and stdout is unchanged.

- Validate GitHub repository and issue response identity and consumed
  evidence before saving; malformed observations preserve the previous cache.
  A missing comment count match or redacted cross-reference requires review
  rather than implying no conflict.

### Added

- Optional SOCKS proxy support with a locked dependency and concise startup errors.

- Offline synthetic demo of an occupied issue and an ambiguous claim, driving
  the real CLI without credentials, live API calls or a model.
- Proposed read-only Linux and Windows CI for lint, tests and fresh distribution
  smoke checks. No publication or PyPI workflow.
- Independently specified 36-case offline benchmark with a frozen oracle,
  explicit limitations and reported mismatches.
- Contributor and security guidance, release criteria, and a plan for measuring
  usefulness without driving up PR volume.
