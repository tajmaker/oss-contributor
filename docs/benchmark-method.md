# Offline triage benchmark

This is a small, reproducible diagnostic for the real CLI, not a live GitHub
recall estimate, a permission check, or a proof of policy compliance. It checks
whether the signals help a human triage before contributing.

## Reproduce

From a source checkout, with the locked dependencies installed:

```sh
uv sync --locked
uv run --locked --offline python tools/benchmark_triage.py
uv run --locked --offline python tools/benchmark_triage.py --json
```

The first command may download dependencies. Run it in the same checkout so
the editable project and local build requirements are already available offline. The benchmark itself uses
`httpx.MockTransport` for all GitHub API calls, accepts no credentials, invokes
no model, and uses temporary local SQLite and packet files. Unknown mock routes
fail the run rather than accessing the network. `--json` includes each case,
the three-way confusion table, misses, gate checks and separate coverage
limitations. No timing numbers are reported because mocked HTTP does not measure
real-world triage time.

The fixture is `tools/triage_benchmark_cases.json`, version 1, SHA-256
`16679d71f7542d68fff9c21a8bf885d889b3df65ac1c21e36d0af0f4ff65bd2e`.
The runner refuses data that differs from that digest. The oracle was fixed
before running and reviewed independently of the results. If a future fixture
error is found, report it, version the new set and retain the original result.
Do not relabel a disagreement to raise the score.

## What the labels mean

The fictional operator is an **external contributor** considering work toward a
patch that may contain AI-generated code. A project's permission to use an AI
tool is separate from permission for that person to work on the issue or
submit changes. For example, an AI policy can permit analysis assistance while
banning generated code; case P13 is blocked for the declared intended use,
not because those statements are logically inconsistent.

The labels denote an ideal triage outcome based on the complete fixture:

| Oracle label | Meaning |
| --- | --- |
| HARD BLOCK | E.g. an open competing PR, a closed issue, an explicit relevant prohibition, or no outside patches allowed. |
| REVIEW | E.g. a soft claim, a conditional or unknown policy, incomplete policy sources, or missing required maintainer invitation. |
| NO OBSERVED CONFLICT | No blocking or ambiguous evidence in the fixture and its applicable contribution policy. Still not authorization; the operator must verify and confirm. |
| UNKNOWN | Deliberately incomplete observation. Do not treat it as clear or include it in measured classification accuracy. |

The cases are 16 availability examples, 13 AI-policy examples, five human
participation examples, and two limitations. The observed machine verdict is a
benchmark mapping of real `oss analyze` signals, **not a new CLI field**:
closed/occupied/unavailable issues or `ai=prohibited` are HARD BLOCK;
`check discussion` or a non-permissive, non-prohibited AI signal is REVIEW;
otherwise NO OBSERVED CONFLICT. A failed observation is UNKNOWN. The current
mapping does not infer eligibility from invitation language. Disagreements
in human participation cases are reported separately from pure availability
and AI-policy judgments.

L01 hides a real competing PR in the fictional situation: the API snapshot is
observably identical to the clean control. L02 returns HTTP 403 for an unavailable
timeline. Both stay outside the accuracy denominator, but the actual verdict
and handoff behavior are reported. Production operation still requires checking
issue ownership and linked or competing work at the source.

## Gate assertions versus classification

For each example the runner tries `prepare` without confirmations, then
(if analysis succeeds) with **simulated** confirmation of both current
revisions and discussion review. This second probe is deliberately mechanical;
it does not mean a human actually confirmed permission. A missed oracle
blocker that yields a packet is reported as a **signal/coverage gap**, not
misrepresented as a failure of the guard for an *observed* hard blocker.

Two additional checks mutate policy wording and issue scope without changing
their classification. They verify that stale confirmations fail without a
packet, and that fresh approvals can create a temporary packet for the clean
control. Output paths are absent on refusal. Exit status is nonzero for a
mandatory gate invariant failure and, in `--strict` mode, any scored oracle
mismatch. Normal mode prints all misses without making this small diagnostic
a blanket release certification.

A meaningful next step is an opt-in human evaluation against ordinary manual
triage. Measure time, missing blockers, false cautions and first-run success,
using reviewed examples and published denominators. Do not infer these outcomes
from a synthetic suite or advertise automated permission checking.

## Initial local run

The first integrated run matched **25/34** scored cases: availability 14/16,
AI policy 10/13, human participation 1/5. Neither of the two predeclared coverage
limitations is in that denominator. This is a sample result, not a claim about
live projects or probability of acceptance.

- Zero packets without review flags (36 cases) and zero packets for eight
  machine-observed hard blockers even with simulated flags.
- Three oracle hard blocks still produced packets when the runner deliberately
  simulated verification that a real operator should not give: a Russian
  prohibition (P03), a prose prohibition (P04), and a ban on outside patches
  (H02). Their classifier labels were not hard blocks. This is evidence for
  the need to read the rules, not evidence that a rejected gate can be bypassed.
- A missing PR state was refused rather than marked REVIEW (A06); a negated
  claim got a caution (A12); a fenced example looked like a prohibition (P07).
  Three invitation/review gaps looked clear (H01, H04, H05). The unobserved
  competing PR looked clear (L01); the unreadable timeline yielded no observed
  record and no packet (L02).
- Both changed-revision checks refused the stale review and accepted current
  confirmations without changing the ordinary clear classification.

Use the command above for results on the exact checkout under review.
