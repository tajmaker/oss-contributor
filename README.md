# OSS Contributor

A local CLI for discovering open issues in public GitHub repositories,
checking contribution rules, and preparing a structured handoff for Codex.

## Quick start

Install Python 3.12+ and uv. Run these commands from the repository root in
PowerShell.

```powershell
uv sync --locked
uv run --locked oss scan --repo maplibre/maplibre-gl-js --language TypeScript --label bug --limit 5
uv run --locked oss list
uv run --locked oss status
uv run --locked oss export --format markdown --out issues.md
```

GitHub's public API works without credentials. For larger scans, supply a
read-only token through `GITHUB_TOKEN` or `GH_TOKEN` in the process
environment. The CLI uses it only in requests to GitHub's API. It does not
read the GitHub CLI credential store.

## Commands

| Command | Behavior |
| --- | --- |
| `scan` | Enumerate recently updated open issues. Repeat `--repo`, `--language` or `--label`. Match any requested primary repository language and require all supplied labels. The default limit is 10 new observations and up to 10 rechecks per repository. |
| `list` | Show fresh open issues. Use `--include-inactive` for closed, unavailable or stale observations. |
| `inspect OWNER/REPO#NUMBER` | Show a cached issue with evidence, policy paths and score factors. |
| `analyze OWNER/REPO#NUMBER` | Refresh and show one issue. |
| `prepare OWNER/REPO#NUMBER` | Refresh the issue and generate a JSON handoff. |
| `status` | Show the cache size and the most recent observation time. |
| `export` | Export cached history with freshness and availability indicators in `json` or `markdown`. |

With no repository flags, `scan` uses MapLibre GL JS, MapLibre Native, Ollama,
llama.cpp, OSRM Backend and Ferrostar. The default database is
`.oss/discovery.sqlite3`. Set `OSS_DB` or place `--db PATH` before the
subcommand to select another database. `prepare` and `export` print to
standard output by default. `--out` creates a new UTF-8 file.

## Review an issue for Codex

Copy an issue identifier from `oss list`, then run `oss analyze` with that
identifier. Check the project policy files and the GitHub issue discussion.
Use `--policy-reviewed` only after verifying that the project permits the
intended AI use. Pass the value of `rules.revision` from that analysis with
`--policy-revision`. If the CLI flags an ambiguous claim or link, check it before
using `--availability-reviewed`. An assigned or closed issue, an open or
merged related PR, or a detected AI prohibition blocks the handoff.

The commands below use an illustrative identifier. Substitute the issue
selected for review.

```powershell
$analysis = uv run --locked oss analyze 'owner/repo#123' | ConvertFrom-Json
$analysis.rules
# Review the listed policy sources before confirming.
uv run --locked oss prepare 'owner/repo#123' --policy-reviewed --policy-revision $analysis.rules.revision --out codex-context.json
```

Open Codex CLI in an appropriate public-project workspace and explicitly ask
it to read the generated JSON. Provide a problem description you reviewed
yourself. The JSON includes the public issue identifier, issue signals,
ranking factors, policy revision and review status. It excludes raw issue text, comments,
repository documents and credentials. The CLI uses read-only GitHub requests
and performs no external writes.

## Ranking and evidence

Issues with a detected AI prohibition rank below every other issue.
Freshness and availability determine order within each policy group, followed
by score. The score sums four factors worth up to 25 points each. Approachability uses difficulty
labels. Reproducibility uses mentions of reproduction steps and code examples.
Demand uses reactions, comments and the `help wanted` label. Testability uses
the repository's test directory and contribution guidance.

Availability uses assignees, progress labels, multilingual claim phrases,
common claim commands and PR
cross-references from the GitHub issue timeline. Ambiguous development
links and cross-repository PR references are flagged for manual review.
Informal claims and PRs missing from the timeline can be missed. Every scan
rechecks up to `--limit` cached issues outside the current results, oldest
first. Closed issues and issues the API reports as unavailable stay in the
history. Observations seven days old or older are stale. Use `analyze` for
an immediate refresh of an individual issue.

Policy discovery checks up to 24 files with common policy names in the
default branch, including nested directories. Explicit AI policies,
`AGENTS.md` and `CONTRIBUTING.md` take priority over general project files.
The CLI records GitHub's SPDX value and signals about AI, tests, DCO sign-off and CLAs. It checks one
level of up to eight policy links to files in public GitHub repositories
through the GitHub API. Off-site and unchecked links appear in `inspect`
and `analyze` for manual review. An unreadable file is recorded alongside
the files that were successfully read. Incomplete coverage and ambiguous
or unknown policies require confirmation. The policy revision fingerprints the
read documents and records coverage gaps. `prepare` checks the revision
again, so a change to the observed documents or gaps requires renewed review.
Pages the CLI could not read still require manual review.
A detected prohibition blocks handoff. Ranked exports are for human review
and may contain third-party text.

Pagination is capped at 10 pages per endpoint traversal. Each scan has a
shared default budget of 200 API attempts, including retries. Change it with
`--request-budget` within the range 1–1,000. A failed repository scan
preserves that repository's previous cache, continues to the next repository
and returns a nonzero exit status. An exhausted budget or an active rate
limit stops the scan and preserves repositories already committed.

## Development

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

See [Phase 1 design](docs/design.md). MIT licensed.
