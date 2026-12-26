# Reference: commands, evidence and the review file

Details for people already using the tool. Start with the [README](../README.md).

## Commands

| Command | Behavior |
| --- | --- |
| `scan` | Read open issues and contribution signals for explicitly selected projects. At least one `--repo` is required. Repeat `--repo`, `--language` or `--label`. Languages match the repository's primary language; all requested labels must match. |
| `list` | Show fresh open cached issues. `--keys` prints one exact key per line. `--include-inactive` includes closed, unavailable and stale observations. |
| `inspect OWNER/REPO#NUMBER` | Show the last cached observation without refreshing. Prints the same as `analyze`. |
| `analyze OWNER/REPO#NUMBER` | Refresh and display an individual issue: a short answer in a terminal, the full JSON record in a pipe or a file. `--json` and `--text` choose one. If GitHub says that the issue moved to another repository, the command stops and says so. |
| `review-template OWNER/REPO#NUMBER` | Refresh evidence and create an unfilled local review record. |
| `prepare OWNER/REPO#NUMBER --review-file PATH` | Recheck current evidence against the completed review file and optionally export a local handoff. |
| `status` | Show cache size and the time of the most recent observation. |
| `export` | Export cached observations to JSON or Markdown. |

The database defaults to `.oss/discovery.sqlite3`. Set `OSS_DB` or pass
`--db PATH` before a subcommand to use a different file. Set `OSS_LOGIN` or pass
`--login YOUR_LOGIN` before a subcommand so that an issue assigned only to you is
not reported as `occupied`. The comparison is local.

When one issue in a `scan` cannot be read, the others are still saved, the failed
one is named and the command exits with status 1. An earlier observation of an
issue that has since moved or been deleted becomes `unavailable`.

The short answer of `analyze` and `inspect` is for people: its wording can change
between versions. Scripts should use `--json`. Every line of it comes from the
record, which has more, such as all quotes, scores and digests. If a redirected
Windows console uses a legacy code page, characters it lacks are shown as `?`.

On narrow terminals, `list` shows a compact record per issue. `list --keys` uses
the same ranking and filters.

`review-template`, `prepare` and `export` write to standard output by default.
Use `--out` to create a new UTF-8 file instead of overwriting an existing file. File output is
written and flushed in the destination directory before publishing it with a
no-replace hard link; supported local filesystems keep the final name complete
or absent. If hard links are unavailable, use standard output. A forcibly
terminated process can leave a temporary staging file; filesystem crash
durability is not guaranteed.

## GitHub access

The public GitHub API can be used without a token. If you need one, supply a
least-privilege read-only token via `GITHUB_TOKEN` or `GH_TOKEN`; the CLI does
not read the GitHub CLI credential store. If your configured proxy uses SOCKS,
install the optional dependency with `uv tool install 'oss-contributor[socks]'`.
The CLI honors the configured proxy and does not silently bypass it.

## How to read the evidence

- **Availability:** an open linked pull request, or an assignee other than the
  account given with `--login`, means `occupied`. A merged pull request on an
  issue that is still open means `check discussion`: it may have fixed only a
  part or merely mentioned the issue. Other signals are progress labels, comments that sound like a
  claim, and available timeline cross-references. An explicit first-person PR
  offer at the start of an unindented issue-author paragraph (currently a narrow
  English heuristic for a non-bot GitHub account) is also a `check discussion`
  cue, reported as `issue_author_pr_offer` in `analyze`. Obvious questions,
  yes/no prompts and some same-line retractions are excluded. An offer is not an
  assignment or proof of competing work. A distinct `comment_work_intent`
  signal covers a narrow English subset of explicit first-person prospective
  work statements in visible comment paragraphs (e.g. "I'd like to work on
  this one."). It requires non-bot comment author metadata, does not identify
  a verified human, and is also only a `check discussion` cue. Other wordings,
  later retractions and complex Markdown may still need manual interpretation.
  The separate Boolean fields `issue_author_branch_reference` and
  `comment_author_branch_reference` indicate a visible HTTPS GitHub tree/ref
  URL with the posting non-bot account's login and the same repository name,
  but a different repository owner. This signals `check discussion` only: the
  link may be a reproduction, a tag or a commit rather than a branch. The tool
  does not verify a fork relationship, ownership, a patch, or assignment and
  neither fetches nor stores the URL. Only bare whitespace-delimited URLs on
  unindented prose paragraph starts are supported; complex Markdown, raw HTML,
  encoded paths, compare links and bodies over the 65,536-character limit
  need manual checking. Unrecognized HTML-like markers stop the scan at their
  line, including code that resembles HTML. Earlier complete lines remain
  eligible. Existing cached observations lack these fields until
  refreshed; newly detected cues invalidate earlier review worksheets.
  A competing PR that never appeared in
  the timeline can be missed. Check GitHub directly before starting.
- **Policy:** selected files on the default branch and a bounded set of linked
  public GitHub documents. AI, test, CLA and DCO signals are heuristics, not
  authoritative interpretations. Off-site or unreadable material needs manual
  review. Examples and unscoped, nested AI policy text are evidence to read,
  not project-wide vetoes. A license does not tell you whether AI assistance
  is welcome. `ai_quotes` holds up to eight sentences about AI use with
  their source file: bans first, then the strictest other limit, then a disclosure
  requirement, then other rules.
  `ban: true` marks an unconditional refusal in a document that binds the
  project, and only that makes `ai` `prohibited`. Recognized wordings are
  familiar English and basic Russian ones; other bans stay `review`. The short
  answer then says that some AI use is refused, or that the project accepts it
  with conditions, going by the sentences it shows. The pull request template is
  read too; the answers it offers, such as "I did not use AI", are never bans.
  Several templates in a `PULL_REQUEST_TEMPLATE` folder are not read, and
  policies in tables or HTML are not quoted. An exception stated in another
  sentence is not connected to a ban, so read the original scopes rather than
  assuming a blanket prohibition. `unchecked_links` lists policy links that were
  not read.
- **Failed reads:** `read_errors` names each file or link that failed to load and
  why. If GitHub did not return the project's list of files, no rule was looked
  for: `files_error` holds the reason, the short answer says that the rules are not
  known, and `analyze` exits with status 1 after printing and saving what it found
  about the issue. `scan` then saves nothing for that repository and keeps its
  earlier records. `review-template` and `prepare` refuse. Run the command again.
- **External PRs:** a separate observation of contribution rules.
  `prohibited` means a short, explicit refusal in the effective contribution
  guide. `review` points to guidance that requires interpretation; `unknown`
  means no relevant readable evidence. None of these states establishes an
  invitation. Use `analyze` to see the source paths before deciding.
- **Ranking:** approachability, reproduction hints, demand and testability.
  A code block or a reproduction heading is not a verified repro; reactions
  are not evidence of acceptance. Scores help sort observations, not decide
  whether a contribution is permitted.
- **Freshness:** cached observations can be stale, even before the seven-day
  threshold. Refresh before acting. Scans are bounded by pagination and a
  request budget; API failure or rate limiting is not a clean result.

## The review file and optional handoff

Start by reading the issue, discussion and original contribution rules.
Generate a separate local review file for the issue you intend to work on:

```sh
oss review-template 'OWNER/REPO#123' --out .oss/review.json
```

The template and packet paths below use the `.oss/` directory that holds the
default database. The tool puts a `.gitignore` there, so Git leaves the folder
out. With a custom database elsewhere, create the output directory first.
If a file already exists, choose a fresh filename rather than overwriting it.
An existing destination or missing output directory is detected before refreshing
GitHub evidence; a final no-replace check still protects against another writer
creating the file.
The template is blank by design. Leave its version, issue identity, timestamp
and both evidence revisions unchanged. A review expires after seven days;
generate a fresh form rather than editing its timestamp. Complete only the
review fields:

| Field | What to write |
| --- | --- |
| `intent` | Your next step: `local_reproduction_plan` or `local_patch_plan`. |
| `participation` | Explain the basis for your assessment of participation. For example, cite generally open participation, a genuine invitation, or the rules you checked for restrictions. An invitation is not required unless the project requires one. |
| `ai_use` | Declare `analysis_only`, `analysis_and_tests` or `analysis_and_code`, and why that scope is permitted. A project may allow one but not another. |
| `discussion_note` | If the issue says `check discussion`, explain which competing-work evidence you checked and what it means. |
| `manual_source_note` | Explain what you checked when using a `manual` source or when coverage is limited. |
| `problem`, `design`, `regression_test` | In your own words: what is wrong, the narrow approach you chose, and how to demonstrate failure before and success after. |

For participation, use `project_open`, `explicit_invitation` or
`no_restriction_found` only if that describes your checks. Use `unknown` or
`ineligible` if you cannot proceed. For AI use, `explicitly_allowed` or
`no_restriction_found` describe a conclusion you reached; `unknown` or
`not_allowed` cannot produce a handoff. No restriction *found by the tool*
is not enough to make either declaration.

For each decision, choose a `basis` that describes what you actually verified,
write a `reason`, and add `sources` from the observation: `issue`,
`policy:CONTRIBUTING.md` (use the exact observed path), `label:help wanted`
(use the observed label), or `comment:123` (use the observed comment ID).
Use `manual` with a note for a project-rule source the tool did not read.
For an issue-specific invitation you checked manually, cite `manual:invitation`
separately and describe the invitation in `manual_source_note`; this is a
self-reported statement, not verified maintainer authority. Both decisions
need either a project policy source or documented manual evidence. An issue
comment or label alone is not a policy. Do not copy a
third-party message, a credential or private data into the form. If you cannot
justify a decision, leave it unconfirmed and don't generate a handoff.

```sh
oss prepare 'OWNER/REPO#123' --review-file .oss/review.json --out .oss/review-context.json
```

`prepare` reads a regular local UTF-8 JSON file up to 64 KiB, refreshes the
evidence and compares it with your review file. It
rejects an empty or outdated review, changed evidence and known hard blockers.
When the blocker is an AI ban, it prints the sentence and its file.
An explicit external-submission ban blocks the external-contributor handoff
even if the AI policy is permissive. This is not a judgment about whether
someone may privately study or reproduce the issue without a handoff.
An affirmative file is a **local operator statement**, not proof of mentor or
maintainer permission; the tool cannot verify that your answers are truthful.
Old confirmation flags are not accepted. A policy evaluator change invalidates
an earlier review even when the documents have not changed; refresh the template.

The packet is optional and local. It contains controlled issue identifiers,
signals, revisions, a review digest and controlled decision values. It does not
include your rationale, design or test notes, or raw issue text, comments,
policy documents or credentials. It starts no agent. If you use a separate tool such as Codex,
provide your own reviewed problem statement, follow the project's rules and
decide explicitly whether to share anything. The full `inspect`, `analyze`
and `export` output can contain third-party text; read it as data. Keep review
files, database and exports local; ordinary output filenames are not guaranteed
to be ignored in other checkouts. Redact credentials, personal and third-party
text before sharing anything. To clean up, close the CLI and remove only the
local files you created and no longer need, not the entire checkout. Check
`git status --short` before staging files. If you intend no AI assistance, you
can stop after triage without creating a handoff.

## Coming from an older preview

Do not use `preview-2026-12-23` with `prepare`. It could accept a stale review
after a Git-symlinked contribution guide was retargeted or its target changed.
Review files made by any earlier preview are rejected now, because the way
policies are read has changed. Generate a new `review-template` and check the
original sources again.
