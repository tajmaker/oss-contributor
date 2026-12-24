# What we learned from using the CLI

These are selected internal, AI-assisted observations of actual public GitHub
issues on 2026-12-23 and 2026-12-24. They are not a representative sample, a human-user
study, or an accuracy estimate. GitHub state changes; recheck it before acting.

## Avoid duplicating a browser bug fix

On [axios/axios#11632](https://github.com/axios/axios/issues/11632), the
published preview at `97445adc9f27edaa711de7ad11e1b0b999624f11` returned
`availability: occupied` and a linked open [PR #11633](https://github.com/axios/axios/pull/11633).
We separately inspected the PR and confirmed that its description explicitly
addresses that issue. We did not start a competing patch.

To inspect the current state, from the tagged preview checkout:

```sh
uv run --locked oss analyze 'axios/axios#11632'
```

This command is read-only. The output can differ as the issue or PR changes.
A linked PR does not establish that its fix is correct or will be accepted;
it is a reason not to duplicate work without coordination.

## A policy-link defect found during dogfooding

While analyzing deck.gl issues on the previous candidate
`8aea73fb93b255d86eaaf24434fcd99791e4db8c`, the CLI interpreted the root-relative
Markdown link `/CONTRIBUTING.md` in the project's README as
`https://github.com/CONTRIBUTING.md`. That incorrectly reported a coverage gap.
The same link points to the repository's contribution guide in GitHub's rendered
README. We verified this against the
[GitHub documentation](https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax#relative-links).

The preview includes [the fix](https://github.com/tajmaker/oss-contributor/commit/97445adc9f27edaa711de7ad11e1b0b999624f11):
resolve a root-relative link against a known repository/ref and retain the
existing restrictions on external links, traversal and bounded reads. The
regression tests use mocked GitHub responses and the observed link. A separate
AI review ran 16 targeted tests and 12 additional URL probes; the published
[CI run](https://github.com/tajmaker/oss-contributor/actions/runs/51398841510)
passed all four jobs. No external issue, PR or comment was created for this
tooling fix.

## Discussion cues missed by older snapshots

On 2026-12-24 we checked further public issues and compared the CLI's observations
before and after narrow changes. The commits below are exact development
snapshots, not all part of the older corrected preview.

| Observed issue | Before | After |
| --- | --- | --- |
| [HTTPX #3986](https://github.com/encode/httpx/issues/3986), an author offered to open a PR in the issue body | `a2f4a18aed9cf8dda3f9db397221c6e4d2216193`: `no conflict found` | [`0ed4da64cbdc4e6148a99c2b2efe6d2da6643c6a`](https://github.com/tajmaker/oss-contributor/commit/0ed4da64cbdc4e6148a99c2b2efe6d2da6643c6a): `check discussion`, issue-author offer |
| [TanStack Table #6734](https://github.com/TanStack/table/issues/6734) and [#6735](https://github.com/TanStack/table/issues/6735), an explicit prospective work statement in a comment | `0ed4da64cbdc4e6148a99c2b2efe6d2da6643c6a`: `no conflict found` | [`e0d46ce177c189915117b36910bb308d32fc6b49`](https://github.com/tajmaker/oss-contributor/commit/e0d46ce177c189915117b36910bb308d32fc6b49): `check discussion`, comment work intent |
| [Starlette #3844](https://github.com/Kludex/starlette/issues/3844) and [Requests #7662](https://github.com/psf/requests/issues/7662), explicit tree links in issue/comment prose | `e0d46ce177c189915117b36910bb308d32fc6b49`: `no conflict found` | [`b0df9518575f9e7dc5e487c31324ad52709ebe52`](https://github.com/tajmaker/oss-contributor/commit/b0df9518575f9e7dc5e487c31324ad52709ebe52): `check discussion`, issue/comment author tree link respectively |

These were live read-only CLI observations, not generated examples. For example,
to refresh the last two from a checkout containing the new cues:

```sh
uv run --locked oss analyze 'Kludex/starlette#3844'
uv run --locked oss analyze 'psf/requests#7662'
```

An observed tree/ref URL may point to a reproducer, a tag or a commit instead
of a competing patch. We do not fetch or verify its target. These additional
cues trigger discussion review rather than an occupied status or a policy
decision. No absence of a cue implies authorization. The
[CLI checks for the last code snapshot](https://github.com/tajmaker/oss-contributor/actions/runs/51602619523)
passed all four Linux/Windows Python 3.12/3.13 jobs (472 tests on Linux and
470 plus two skips on Windows); passing tests do not measure real-world
recall.

## What the tool still cannot prove

Not all competing PRs appear in issue timelines, and policy language is not
always recognized. The [synthetic benchmark](benchmark-method.md) documents
historical missed hard blockers and cases requiring manual review. A missing signal
is not permission. Compare CLI results with original project rules and linked
work. The optional local handoff does not authorize a submission.

If you try the preview, report reproducible discrepancies with redacted steps
in [GitHub Issues](https://github.com/tajmaker/oss-contributor/issues). Do not
include private repository contents, tokens or personal data.

AI disclosure: ChatGPT native Dot agents performed the internal observations,
implementation, independent AI review and drafting under the repository
owner's direction.
