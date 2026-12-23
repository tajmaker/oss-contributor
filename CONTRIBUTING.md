# Contributing to OSS Contributor

Thanks for improving the CLI. Pick a change you understand and keep it useful to
people and projects, not a source of extra review traffic. Discuss
new behavior or broad design changes with the maintainer before implementation.
Check for existing issues and PRs; do not claim work or submit duplicates.

## Local checks

Use Python 3.12 or newer and uv from a source checkout.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked python examples/offline_demo.py
```

Use fictional or redacted fixtures and mocked GitHub requests in tests. Test the
observable CLI behavior, including incomplete evidence and refusals, not only
the internal happy path. Never use real credentials, private repository content
or personal information in fixtures. Do not make tests post to GitHub or call a
model.

## Before opening a PR

- Explain the problem, intended scope and trade-offs in your own words.
  Include a reproduction, a focused test and how you verified the change.
  Separate unrelated refactors from behavior changes.
- If AI assisted your work, read and understand every change, verify it
  independently, disclose the material assistance, and represent authorship
  accurately. You should be able to explain the decision and maintain your patch.
  Do not automate comments, issue claims, PR creation or approval.
- Preserve read-only GitHub access, local data minimization and human review.
  Show any change to the CLI, cache or handoff schema explicitly. Claims of
  availability or permission must describe their evidence and limits.

These are guidelines for **this** repository. Other projects set their own
contribution policies. For sensitive reports, see [SECURITY.md](SECURITY.md).
