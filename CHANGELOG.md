# Changelog

## Unreleased

- A failed read of the project's files no longer sounds as if there were no AI
  rules. The short answer says that the rules are not known and why, such as
  "HTTP 502" or "network failure", and `analyze` exits with status 1. `scan`
  reports the repository as failed and keeps its earlier records.
- Files and links that failed to load are shown with the reason. A list of files
  that GitHub cut short and an unreadable shared guide of the owner are shown too.
- The full record has two new fields, `files_error` and `read_errors`. Review files
  made with 0.1.1 stay valid.

## 0.1.1

- **AI rules in the short answer:** when no ban is recognized, the heading now says
  that some AI use is refused, if a quoted sentence refuses it, or that the project
  accepts AI use with conditions, if a quoted sentence says so.
- The pull request template is read as a project rule. Many projects ask there to
  confirm that no AI was used. Such an answer is quoted, but it is not a ban.
- More wordings of a ban are recognized, such as "AI-generated/assisted content is
  forbidden" and "the use of any AI tools for this project is prohibited".
- Fewer false bans: a limit on large or unreviewed AI-made changes, on autonomous
  agents or on text in issues, and a sentence that only opens a list ("is prohibited
  for:"), no longer count as a ban on all AI-made contributions.
- Conditions such as "the human developer understood every line" are quoted.
- Review files made before this version have to be created again.

## 0.1.0

The first version on PyPI. Changes since the source previews of December 2026:

### Changed

- **Output of `analyze` and `inspect`:** in a terminal they now print a short
  answer: whether the issue looks taken and why, the strictest AI rules, and what
  to open. The JSON record is unchanged and is still what a pipe or a file gets,
  so scripts that read standard output keep working. A program that runs `oss` in
  a pseudo-terminal should pass `--json`. `--text` forces the short answer.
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
- Recognize populated `To Reproduce` issue sections as a reproduction-ranking
  hint, not a verified reproduction. Ignore common placeholder-only, quoted
  and example-template sections. No change to availability, policy or handoff
  requirements; this is not a general Markdown parser.
- Policy evaluator v4 binds the selected canonical Git-symlinked contribution
  guide's alias and target identities and resolution outcome to the policy
  revision. Resolve only one verified, same-repository, same-tree hop; unresolved
  guide evidence is a coverage gap, and no review can be created when that
  evidence lacks a trustworthy revision. Bind observed incomplete inherited
  owner trees to their revision, without inferring absence from a missing owner
  repository. Other unread or unobserved policy sources remain limitations.
  Generate new review templates; prior ones are invalid.

- Detect a narrow explicit issue-author PR offer and a separate prospective
  work statement in a comment from a non-bot account. Both are advisory
  `check discussion` cues; neither establishes assignment or permission.
  Newly detected evidence invalidates earlier review worksheets.
- Record independent issue and comment author tree-link cues for a bare
  same-name GitHub repository `/tree/` URL whose owner path matches the
  posting account's login.
  These are advisory only: the tool does not verify a fork, patch, ownership
  or assignment, and does not fetch or retain the URL. Compare links, complex
  Markdown and ambiguous HTML-like content may be missed. Newly detected
  evidence invalidates earlier review worksheets.

- Local file output no longer exposes a partial destination on write failure.
  Publication uses an atomic no-replace hard link on supported filesystems;
  unsupported filesystems fail safely and stdout is unchanged.
- Reject an existing `--out` path or missing output directory before fetching
  GitHub evidence for a review or handoff; retain the no-replace race guard.

- Validate GitHub repository and issue response identity and consumed
  evidence before saving; malformed observations preserve the previous cache.
  A missing comment count match or redacted cross-reference requires review
  rather than implying no conflict.

- An issue transferred to another repository (HTTP 301) is recorded as
  unavailable. Previously one moved issue in the cache made every later scan of
  that repository fail. The redirect is reported, not followed.

- `scan` saves the issues it could read when another one fails, is malformed or
  exceeds the pagination limit, and when the request budget or rate limit runs
  out midway. Failed issues are named, keep their previous record, and the
  command still exits with status 1. Previously one such issue discarded every
  observation for its repository.

- **Availability:** a merged pull request that mentions an open issue is now
  `check discussion`, not `occupied`: it may have fixed only a part or merely
  referred to the issue. `prepare` then asks for a `discussion_note`.
  An open pull request still means `occupied`.
- **AI policy:** `analyze`, `inspect` and JSON `export` show `ai_quotes`, the
  sentences of the project's documents that restrict AI use, with their source.
  `prepare` quotes the ban it refuses on. The handoff packet still contains no
  policy text.
- An unconditional ban on AI-made contributions is recognized as one sentence
  among other text in a contribution guide, `AGENTS.md`, `GOVERNANCE.md` or an
  AI policy in the root or `.github`, including common wordings such as
  "we do not accept AI-generated code" and basic Russian ones. Previously the
  whole document had to consist of known phrases. Conditional rules, quotations,
  code and examples remain `review`. A standalone "see our AI policy" sentence
  delegates to the linked document wherever it stands in the guide.
- More wordings of a ban are recognized: refusals with a reason ("not accepted, as
  they ..."), "refrain from submitting", "using AI to write code is
  unacceptable", "if your code is generated by AI, it will be closed". A ban in
  the contributing section of the README counts as well. Limits on a directory
  or on the manner ("as is", "to skip review") are read as conditions.
- Among `ai_quotes`, bans come first, then the strictest other limit, such as "no
  unsupervised agentic tools", then the duty to disclose, then the rest. General
  remarks in an AI policy ("you accept full responsibility for it") are no longer
  quoted. The order does not affect the `ai` signal, `ban` or earlier review files.
- License text is no longer quoted. Underlined Markdown and reST headings are understood.
- Copies of other projects in `vendor/`, `node_modules/` and similar directories
  are not read as project rules. When there are more policy links than the
  limit, links from binding guidance are checked first, and those on AI first
  among them. A guide can link to an AI rules file with any name, such as
  `AI_PROMISE.md`.
- Links to files named with underscores, such as `AI_POLICY.md`, are now
  followed. They were ignored, without a coverage warning, unless the link text
  itself mentioned an AI policy.
  Policy evaluator versions 5 and 6 invalidate earlier review files.

### Added

- The default `.oss` folder gets a `.gitignore`, so that running the tool inside
  another project's checkout does not add files to your next commit.

- `--login YOUR_LOGIN` or `OSS_LOGIN`: an issue assigned to you alone is no
  longer `occupied`; one shared with other assignees is `check discussion`.
  Without the option every assignee counts as before. The comparison is local.

- Optional SOCKS proxy support with a locked dependency and concise startup errors.

- Offline synthetic demo of an occupied issue and an ambiguous claim, driving
  the real CLI without credentials, live API calls or a model.
- Read-only Linux and Windows CI with Python 3.12 and 3.13 for lint, formatting,
  tests, distribution builds and installed-wheel smoke checks. The sdist is
  built but not independently installed.
- PyPI packaging: metadata, the command `oss-contributor` next to `oss` so that
  `uvx oss-contributor` works, and a workflow that publishes a `v*` release with
  trusted publishing, without a stored token.
- Independently specified 36-case offline benchmark with a frozen oracle,
  explicit limitations and reported mismatches.
- Contributor and security guidance, release criteria, and a plan for measuring
  usefulness without driving up PR volume.
