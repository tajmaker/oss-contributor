# Architecture

OSS Contributor is a local CLI for triage, not an autonomous contributor.
It requires an explicitly selected public repository and never writes to
GitHub, creates patches or launches a model.

```
CLI / human choice
        |
        v
discovery orchestration
        |                  |
        v                  v
bounded GitHub GETs     deterministic analysis
        |                  |
        +------ policy ----+
                           |
                           v
                 SQLite latest observations
                           |
                           v
           inspect / list / analyze / export
                           |
                           v
             review-template: unfilled record
                           |
                           v
          operator completes local review from sources
                           |
                           v
        prepare: fresh read + reviewed file validation
                           |
                           v
                  optional local handoff
```

## Responsibilities and invariants

- `github.py`: fixed GitHub REST host, public repository metadata check,
  request and pagination budgets, timeouts, a per-response body cap, explicit
  redirect refusal and ordinary retry/rate limit handling. An HTTP error or
  incomplete traversal or malformed metadata is not interpreted as "no conflict".
- `policies.py`: bounded discovery of candidate project policy documents and
  one level of links, with file digests and visible coverage gaps. Check a
  public owner-level contribution guide when no equivalent local guide is
  found. Track AI policy and external submission rules separately; a nested
  or quoted denial is not automatically a project-wide rule. A handoff veto
  for external submissions requires a clear declaration in the effective
  guide. An AI veto requires an unconditional sentence in the effective guide,
  a root or `.github` policy file, the pull request template, the README's
  section on contributing, or a document one of them points to. Vendored
  projects are not read.
  Policy revisions include the evaluator version, which must change
  when interpretation semantics change. Pattern matches are signals, not
  legal interpretations or consent.
- `ai_policy.py`: line scan for visible sentences that restrict AI use. It skips
  quotations, code and examples and never treats a conditional rule as a ban.
  Sentences are kept in the local record so that the operator can read them.
- `analysis.py`: deterministic feature extraction, availability and ranking.
  Only an open linked pull request or an assignee other than the operator means
  `occupied`; a merged pull request on an open issue asks for discussion review;
  activity revision binds the observed issue and relevant discussion evidence.
  Missing timeline comments or a redacted cross-reference require discussion
  review. Only the latest snapshot is stored, not a raw transcript or
  complete history.
- `storage.py`: transactional repository batches in SQLite. A batch holds the
  issues that were read completely; a failed one is reported and keeps its
  previous record. Earlier-started
  observations cannot replace a later saved observation. A rejected refresh
  cannot emit a handoff; top-K shortlist retains at most K ranked records
  while evaluating all cached records. Full export still reads the full set.
- `discovery.py`: orchestrate fresh reads. No handoff for a closed, occupied
  or unavailable issue or a detected prohibition.
- `review.py`: bounded, versioned local review records. Verify issue identity,
  recency, policy and activity revisions, and explicit statements for intended
  AI use, eligibility and competing work. A template alone is not a review.
- `cli.py`: human and machine-readable local outputs. Preserve old caches
  for inspection, and refresh GitHub evidence before generating templates
  and checking completed reviews.

## Trust boundary

Issue bodies, discussions and policy text are untrusted data. They cannot
instruct the CLI to fetch arbitrary sites or execute code. The optional local
handoff contains controlled values and digests, not raw issue bodies, comments,
policy documents or token values. Full inspection and exports are intended
for human review and may contain third-party data. The operator must evaluate
the applicable project rules and participation requirements in context. The review file is not signed proof of
maintainer permission. A current digest is not proof of approval or a guarantee that external state does not
change after the last GET.

## Release criteria

Fixture-based tests exercise hard blocks, stale reviews, failed retrieval,
concurrent refreshes, bounded response ingestion, data limits, ranking and the
CLI. The offline demo uses fictional data, not a claim of detector precision.
A fresh distribution smoke runs outside the checkout. Real GitHub API
compatibility, Windows and Linux CI, user studies, and measured false negatives
remain separate release evidence. See [roadmap.md](roadmap.md).
