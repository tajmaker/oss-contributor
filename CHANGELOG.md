# Changelog

## Unreleased

### Changed

- **Scan compatibility:** `scan` requires at least one explicit `--repo OWNER/REPO`.
  It no longer scans a predefined list when no repositories are selected.
- **Handoff compatibility:** `prepare --review-file PATH` replaces the
  previous confirmation flags. Run `review-template`, check the original
  sources, and complete the operator decisions for intended AI use,
  participation and availability. The CLI rejects unfilled, outdated,
  incompatible or stale records and emits no packet for known hard blockers.
  The review expires after seven days and requires the stable GitHub issue ID.
  A review record is a statement by its operator, not proof of permission.
- The SQLite table format is unchanged. Existing observations can still be
  read; older records lack an activity revision, and older policy digests
  should not be reused. Create a fresh review template to refresh both revisions
  before preparing. Handoff JSON is now schema version 2: both evidence revisions
  are retained, and the controlled decisions and the local review digest replace
  the old flag-based approval fields. Free-text rationale stays in the form.
- Resource limits now include an 8 MiB cap on a streamed API response.
  Unsupported content encodings and oversized replies are rejected instead of
  being read in full. Shortlist display retains only the top requested items;
  export still includes the full cached ranking.
- Policy discovery considers an owner's public default contribution guide
  when appropriate, records incomplete coverage, and keeps a readable trail
  to the policy sources. These are signals for human review, not permission.
- Show external-PR policy separately from AI policy. Explicit bans in the
  effective contribution guide block local handoffs; conditional, quoted,
  illustrative and unscoped text remains evidence for review. Policy evaluator
  changes invalidate review files even when source documents are unchanged.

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
