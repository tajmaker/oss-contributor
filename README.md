# OSS Contributor

Phase 1 is a local CLI for discovering open issues in public GitHub repositories,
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
| `scan` | Enumerate recently updated open issues. Repeat `--repo`, `--language` or `--label`. Match any requested primary repository language and require all supplied labels. The default limit is 10 issues per repository. |
| `list` | Show the cached ranking. |
| `inspect OWNER/REPO#NUMBER` | Show a cached issue with evidence, policy paths and score factors. |
| `analyze OWNER/REPO#NUMBER` | Refresh and show one issue. |
| `prepare OWNER/REPO#NUMBER` | Refresh the issue and generate a JSON handoff. |
| `status` | Show the cache size and the most recent observation time. |
| `export` | Export cached issues in `json` or `markdown` using `--format`. |

With no repository flags, `scan` uses MapLibre GL JS, MapLibre Native, Ollama,
llama.cpp, OSRM Backend and Ferrostar. The default database is
`.oss/discovery.sqlite3`. Set `OSS_DB` or place `--db PATH` before the
subcommand to select another database. `prepare` and `export` print to
standard output by default. `--out` creates a new UTF-8 file.

## Review an issue for Codex

Copy an issue identifier from `oss list`, then run `oss analyze` with that
identifier. Check the project policy files and the GitHub issue discussion.
Use `--policy-reviewed` only after verifying that the project permits the
intended AI use. If the CLI flags an ambiguous claim or link, check it before
using `--availability-reviewed`. An assigned or closed issue, an open or
merged related PR, or a detected AI prohibition blocks the handoff.

The commands below use an illustrative identifier. Substitute the issue
selected for review.

```powershell
uv run --locked oss analyze 'owner/repo#123'
uv run --locked oss prepare 'owner/repo#123' --policy-reviewed --out codex-context.json
```

Open Codex CLI in an appropriate public-project workspace and explicitly ask
it to read the generated JSON. Provide a problem description you reviewed
yourself. The JSON includes the public issue identifier, issue signals,
ranking factors and review status. It excludes raw issue text, comments,
repository documents and credentials. The CLI uses read-only GitHub requests
and performs no external writes.

## Ranking and evidence

Availability comes first. Within each availability group, the score sums
four factors worth up to 25 points each. Approachability uses difficulty
labels. Reproducibility uses mentions of reproduction steps and code examples.
Demand uses reactions, comments and the `help wanted` label. Testability uses
the repository's test directory and contribution guidance.

Availability uses assignees, observed discussion claims and PR
cross-references from the GitHub issue timeline. Ambiguous development
links and cross-repository PR references are flagged for manual review.
Informal claims and PRs missing from the timeline can be missed. The cache
preserves previous observations across limited scans. Refresh an issue
with `analyze` when current status matters.

Policy discovery checks common file names in the repository root, `.github`
and `docs`. It records GitHub's SPDX value and signals about AI, tests, DCO
sign-off and CLAs. Rules mentioned in other files or elsewhere in the project
require manual verification. The AI check recognizes a small set of explicit
phrases. Unknown and ambiguous policies require manual review. A detected
prohibition blocks handoff. Ranked exports are for human review and may
contain third-party text.

The client paginates and retries transient failures. For a rate limit with
a longer wait, it reports when to retry. A failed repository scan preserves
the previous cache for that repository.

## Development

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

See [Phase 1 design](docs/design.md). MIT licensed.
