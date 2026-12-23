# OSS Contributor

A local, read-only CLI for checking whether a public GitHub issue is worth
working on, before you write a patch. Scan projects you already use, inspect
signs of competing work and contribution rules, and keep the latest observations
in SQLite.

**No GitHub writes, code generation, model calls, or automatic PRs.** A missing
signal is not permission; check the original sources and decide how to proceed.

## Start here

From a source checkout with [uv](https://docs.astral.sh/uv/getting-started/installation/)
and Python 3.12 or newer:

```sh
uv sync --locked
uv run --locked oss --help
uv run --locked --offline python examples/offline_demo.py
```

The demo uses an invented repository and mocked GitHub responses. One issue has
a related open PR; a second needs human review of its policy and an ambiguous
claim. It does not use your credentials, contact GitHub, call a model, or retain
its temporary database. Setting up the Python dependencies may need internet
access; running the demo with those dependencies already installed does not.

To look at a project you know, replace the example identifiers with your own:

```sh
uv run --locked oss scan --repo OWNER/REPO --limit 3
uv run --locked oss list
uv run --locked oss analyze 'OWNER/REPO#123'
```

Use `analyze` to refresh one issue and show the factors and policy paths behind
the cached shortlist. Review the linked PRs and original project rules; do not
claim or submit work on the strength of a score. Keep your first scan small.
The public GitHub API can be used without a token. If you need one, supply a
least-privilege read-only token via `GITHUB_TOKEN` or `GH_TOKEN`; the CLI does
not read the GitHub CLI credential store. If your configured proxy uses SOCKS,
install the optional dependency with `uv sync --locked --extra socks` and
include `--extra socks` in subsequent `uv run --locked` commands. The CLI
honors the configured proxy and does not silently bypass it.

## Commands

| Command | Behavior |
| --- | --- |
| `scan` | Read open issues and contribution signals for explicitly selected projects. At least one `--repo` is required. Repeat `--repo`, `--language` or `--label`. Languages match the repository's primary language; all requested labels must match. |
| `list` | Show fresh open cached issues. `--include-inactive` includes closed, unavailable and stale observations. |
| `inspect OWNER/REPO#NUMBER` | Show the last cached observation, signals and policy paths without refreshing. |
| `analyze OWNER/REPO#NUMBER` | Refresh and display an individual issue. |
| `prepare OWNER/REPO#NUMBER` | Recheck evidence and export a local structured handoff for human-reviewed follow-up. |
| `status` | Show cache size and the time of the most recent observation. |
| `export` | Export cached observations to JSON or Markdown. |

The database defaults to `.oss/discovery.sqlite3`. Set `OSS_DB` or pass
`--db PATH` before a subcommand to use a different file.
`prepare` and `export` write to standard output by default; `--out` creates
a new UTF-8 file instead of overwriting an existing file. File output is
written and flushed in the destination directory before publishing it with a
no-replace hard link; supported local filesystems keep the final name complete
or absent. If hard links are unavailable, use standard output. A forcibly
terminated process can leave a temporary staging file; filesystem crash
durability is not guaranteed.

## How to read the evidence

- **Availability:** assignees, progress labels, comments that sound like a
  claim, and available timeline cross-references. A competing PR that never
  appeared in the timeline can be missed. Check GitHub directly before starting.
- **Policy:** selected files on the default branch and a bounded set of linked
  public GitHub documents. AI, test, CLA and DCO signals are heuristics, not
  authoritative interpretations. Off-site or unreadable material needs manual
  review. A license does not tell you whether AI assistance is welcome.
- **Ranking:** approachability, reproduction hints, demand and testability.
  A code block or a reproduction heading is not a verified repro; reactions
  are not evidence of acceptance. Scores help sort observations, not decide
  whether a contribution is permitted.
- **Freshness:** cached observations can be stale, even before the seven-day
  threshold. Refresh before acting. Scans are bounded by pagination and a
  request budget; API failure or rate limiting is not a clean result.

## Optional handoff

After `analyze`, open the project rules and discussion yourself. Confirm that
your **intended use** is allowed, check that the issue is still open for
contribution, and keep third-party text out of model instructions.

The first release milestone requires human confirmation even for an apparently
permissive policy. After reviewing the sources, provide `--policy-reviewed`,
`--policy-revision` from `rules.revision`, and `--availability-revision` from
`availability_revision` in the fresh `analyze` result. Add
`--availability-reviewed` only when it says `check discussion` and you have
reviewed the conflicting evidence.

```sh
uv run --locked oss prepare 'OWNER/REPO#123' --policy-reviewed --policy-revision POLICY_REVISION --availability-revision ACTIVITY_REVISION --out review-context.json
```

Replace both revision placeholders with the observed values. `prepare`
refreshes before generating the packet; if the evidence changes, inspect the new
result instead of reusing an old confirmation. Hard blockers such as a detected
prohibition or an occupied issue cannot be cleared with a review flag.

The packet is optional and local. It contains controlled issue identifiers,
signals and revisions, not raw issue text, comments, policy documents or
credentials. It starts no agent. If you use a separate tool such as Codex,
provide your own reviewed problem statement, follow the project's rules and
decide explicitly whether to share anything. The full `inspect`, `analyze`
and `export` output can contain third-party text; read it as data.

## Development

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

See the [design](docs/design.md), [offline benchmark](docs/benchmark-method.md),
[release roadmap](docs/roadmap.md),
[changelog](CHANGELOG.md), [contribution guide](CONTRIBUTING.md) and
[security policy](SECURITY.md).
Licensed under [MIT](LICENSE).
