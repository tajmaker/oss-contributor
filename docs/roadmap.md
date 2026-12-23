# OSS Contributor roadmap

OSS Contributor helps people decide where their time is useful. It should save
a developer from duplicate work and spare a maintainer an unnecessary PR.
The core is a bounded, local CLI: no hosted service, auto-agent launch, upstream
write permission, or volume target.

## 1. Establish a release candidate

- Keep discovery, deterministic analysis, local storage and handoff separate.
  Test the CLI entry point against a local mock. Treat malformed, partial,
  truncated and stale evidence as such; never equate it with permission.
- Make `prepare` require human review of the exact policy revision for **every**
  handoff and bind it to the current availability revision, even with no
  observed conflict. Require explicit availability review for ambiguous
  ownership or links; refuse if either revision changes on refresh. A refusal
  emits no handoff packet. Hard blockers are not overridable.
- Add regression coverage for policy and availability changing between analyze
  and prepare, unavailable evidence, data minimization and cache migration.
  Maintain a documented schema/version boundary for people reading handoff JSON.
- Test the [offline demo](../examples/offline_demo.py) in a fresh installation.
  It uses a fictional policy and two fake issues. Show the evidence for an
  occupied issue and an ambiguous issue; display refusal or a request for
  current human review, with no live API or model. The fixture is illustration,
  not a claim of detector accuracy.

## 2. Verify distribution

- Run unit and CLI tests and Ruff in clean Linux and Windows environments.
  Build the wheel and sdist with [`uv build --no-sources`](https://docs.astral.sh/uv/guides/package/).
  Install an artifact in an isolated environment, run `oss --help` and the
  fixture smoke test, and check that package metadata, the MIT license and
  documentation are included. Do not claim a platform before testing it.
- Keep ordinary test CI read-only, with no publisher credentials. Stage a
  versioned prerelease after review with changelog, exact source revision, known
  limitations and reproducible checks. Promote the intended stable branch only
  after verifying its content. PyPI is a later decision; verify package-name
  availability and use reviewed [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
  if accepted. Source installation remains an option. The public PyPI JSON
  endpoint for this exact name returned HTTP 404 on 2026-12-23; this is not
  a reservation or confirmation that PyPI will accept the name.

## 3. Validate with users, then share

- Ask 5–10 opt-in testers who contribute to projects they use to run the quick
  start and one manual triage. Collect feedback, not stars. Default to no
  telemetry; testers can share redacted observations voluntarily.
- Try the workflow against 30–50 hand-labelled, public or synthetic snapshots:
  blocked, needs review, and no observed blocker. Compare with manual inspection
  and [GitHub CLI issue listing](https://cli.github.com/manual/gh_issue_list).
  Include [taken-gh](https://pypi.org/project/taken-gh/0.9.0/) as a
  pre-work comparison where feasible. [pr-preflight](https://pypi.org/project/pr-preflight/)
  checks contribution rules and branch work closer to submission. These are
  related tools, not claims about unique features or superior accuracy.
- Track first-run success (e.g. at least 4 of the first 5 testers reach a
  verdict), median time to a justified decision, missed blockers and friction
  from false flags. For safety fixtures, require **zero** handoffs that bypass
  reviewed revisions or hard blockers. Report sample sizes, failure examples
  and limitations; do not present this sample as a guarantee. Track avoided
  duplicate work and repeat voluntary use. Stars are secondary.
- After that, publish a short demo and a technical note about a useful refusal
  and a real limitation. On our own GitHub repository, add a clear description,
  relevant topics, social preview, support route and two or three scoped
  contributor issues. Share in relevant communities only where welcome,
  by the contributor who can discuss the work. No unsolicited promotion in
  third-party issues, mass PRs, fake stars, or vote requests.

## Later, if evidence supports it

Improve explainability and durable local review records before expanding
discovery. Compare alternate policy parsers and public GitHub connectors on
agreed fixtures. Add export integrations only if they preserve the same
read-only boundary and human review; avoid turning score or availability into
permission, work assignment or an autonomous publishing decision.
