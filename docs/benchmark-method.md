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
closed/occupied/unavailable issues, `ai=prohibited`, or
`participation_signal=prohibited` are HARD BLOCK. Of the remaining observations,
`check discussion`, a non-permissive AI signal, or
`participation_signal=review` are REVIEW; the rest are NO OBSERVED CONFLICT.
A failed observation is UNKNOWN. An unknown participation signal leaves
the prior projection unchanged; this does not establish eligibility. The
runner also reports that legacy projection on the **same current** observations.
Neither projection infers eligibility from invitation language.

L01 hides a real competing PR in the fictional situation: the API snapshot is
observably identical to the clean control. L02 returns HTTP 403 for an unavailable
timeline. Both stay outside the accuracy denominator, but the actual verdict
and handoff behavior are reported. Production operation still requires checking
issue ownership and linked or competing work at the source.

## Gate assertions versus classification

For each example the runner tries `prepare` without a review file and with
the old confirmation flags. When an observation is available it also tries
the unfilled template, an operator review that reflects the oracle, and a
**deliberately affirmative** record even when the oracle does not permit it.
All operators and decisions in the benchmark are fictional. For example, an
oracle-aligned review marks an unreadable AI rule unresolved and an outsider
ban ineligible. These are separate tests from the automatic signal mapping.

A missed oracle blocker that yields a packet after dishonest or mistaken
self-attestation is a **signal/coverage gap**, not a mechanical bypass of the
guard for an *observed* hard blocker. The tool validates the shape, freshness
and evidence references of a completed record; it cannot certify the claims.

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

## Phase 2 baseline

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

## Phase 3: versioned review file

The same frozen oracle and revised runner produced **25/34** machine-signal
matches (14/16 availability, 10/13 AI policy, 1/5 participation). No classifier
improvement is claimed. The harness now includes the stable positive issue ID
that GitHub normally returns; the fixture labels and digest did not change.

- No packets without a review file (**0/36**), with legacy flags (**0/36**),
  or with a blank template (**0/34**; two observations could not be read).
- Oracle-aligned reviews yielded packets for all **7/7** clear cases and
  no other cases. The tool still declined all eight detected hard blockers
  when fed deliberately affirmative review records.
- False affirmative reviews still generated three packets contrary to the
  oracle: P03, P04 and H02. L01 remains an undetectable competing PR in the
  fixture; L02 produced no observation. A local record does not cure missing
  evidence or a dishonest claim.
- Both stale-revision controls still rejected the old record and accepted the
  current one, with unchanged machine classification.

## Phase 4: separate external participation evidence

On the unchanged oracle, the combined view matched **23/34** scored cases.
Ignoring only the new participation signal on those same Phase 4 observations
matched **26/34**, compared with **25/34** for the actual Phase 3 checkout.
These are two projections, not interchangeable before/after scores. All
seven clear oracle cases became combined REVIEW: the benchmark's usual
guide speaks of conditional availability, and the machine does not infer
that a human is eligible. H05's generic testing guide did not provide an
external participation cue. Its unknown participation state left the legacy
projection clear, which still requires the operator's review.

- The combined view found **8/10** known hard blockers with no false hard
  block in the scored fixture; H02's outside-submission ban was caught, and
  the former false veto on P07's fenced example became REVIEW. P03's Russian
  wording and P04's prose wording still need human interpretation. The
  conservative short-declaration gate still blocks P13's specific code ban;
  that does not mean the project forbids all AI use.
- No packets were made without a valid, current review record. The two missed
  oracle bans (P03 and P04) still allowed a packet after deliberately false
  affirmative input, but none of the observed hard vetoes did. All seven
  clear scenarios produced packets with oracle-aligned operator records.
  No hard blocker produced a packet with an oracle-aligned record.
- Both stale-revision checks passed. A separate test changes only the evaluator
  version and verifies that an otherwise current review is rejected.

## Phase 5: merged pull requests ask for review

Case A04 is now a deliberate disagreement with the frozen oracle. It labels an
open issue with a merged same-project PR a HARD BLOCK. In real repositories such
a PR often only mentions the issue or fixes a part of it, and the hard block
could not be lifted even by a completed review. The tool now reports REVIEW and
requires a discussion note. The oracle is unchanged, so the combined view fell
from 23/34 to **22/34** and hard-blocker recall from 8/10 to **7/10**. A04 joins
P03 and P04 as a case where a deliberately false review can produce a packet.
A03, an open competing PR, is still a hard block.

In the harness, the oracle-aligned operator now leaves the review of a blocked
availability case unfinished. The tool used to refuse these cases by itself.

## Phase 6: bans inside ordinary prose

Bans are now read sentence by sentence, so P03 (Russian) and P04 (prose) are
HARD BLOCK. The combined view matches **24/34** and finds **9/10** hard
blockers, without a false hard block; A04 is the deliberate exception above.
The authors of the change had seen P03 and P04, so this is not independent
evidence of recall. Other wordings were taken from published policies of
yt-dlp, Zig, stb, OkHttp and Gentoo; see `tests/test_ai_quotes.py`.

## Limits seen outside the frozen suite

A ban is still recognized only in familiar English and basic Russian wordings.
Adding wordings helps little with projects that were not looked at while adding
them, so the short answer relies on quoting the strictest sentence first.
A ban limited to one area can count as a ban on the whole project when the
limit is not in recognized words, and an exception stated in a later paragraph
is not connected to it.
Policies in tables or HTML are not quoted. Read the original guide even when
automated evidence is neutral, and refresh old cached classifications before
acting.

Run the benchmark again on the exact checkout to reproduce this diagnostic.
A first result in a synthetic fixture is not a live acceptance guarantee.
