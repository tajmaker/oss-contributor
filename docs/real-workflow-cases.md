# What we learned from using the CLI

These are selected internal, AI-assisted observations of actual public GitHub
issues on 2026-12-23. They are not a representative sample, a human-user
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

## What the tool still cannot prove

Not all competing PRs appear in issue timelines, and policy language is not
always recognized. The [synthetic benchmark](benchmark-method.md) documents
two missed hard blockers and cases requiring manual review. A missing signal
is not permission. Compare CLI results with original project rules and linked
work. The optional local handoff does not authorize a submission.

If you try the preview, report reproducible discrepancies with redacted steps
in [GitHub Issues](https://github.com/tajmaker/oss-contributor/issues). Do not
include private repository contents, tokens or personal data.

AI disclosure: ChatGPT native Dot agents performed the internal observations,
implementation, independent AI review and drafting under the repository
owner's direction.
