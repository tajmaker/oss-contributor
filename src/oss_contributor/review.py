"""An operator's local decision record, not authentication or repository permission."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .analysis import Issue
from .github import DiscoveryError, repository
from .storage import FRESH_FOR

MAX_REVIEW_BYTES = 65_536
Note = Annotated[str, StringConstraints(max_length=2000)]
Source = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Sources = Annotated[list[Source], Field(max_length=32)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class StrictFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Participation(StrictFields):
    basis: Literal[
        "unknown", "ineligible", "project_open", "explicit_invitation", "no_restriction_found"
    ]
    sources: Sources
    reason: Note


class AIUse(StrictFields):
    scope: Literal["unknown", "analysis_only", "analysis_and_tests", "analysis_and_code"]
    basis: Literal["unknown", "not_allowed", "explicitly_allowed", "no_restriction_found"]
    sources: Sources
    reason: Note


class ReviewRecord(StrictFields):
    review_version: Annotated[int, Field(ge=1, le=1)]
    issue_key: Annotated[str, StringConstraints(min_length=3, max_length=256)]
    github_issue_id: Annotated[int, Field(gt=0, lt=2**63)] | None
    policy_revision: Digest
    availability_revision: Digest
    observed_at: Annotated[str, StringConstraints(min_length=20, max_length=40)]
    intent: Literal["unknown", "local_patch_plan", "local_reproduction_plan"]
    participation: Participation
    ai_use: AIUse
    discussion_note: Note
    manual_source_note: Note
    problem: Note
    design: Note
    regression_test: Note


def review_template(issue: Issue) -> dict:
    """Produce a deliberately unfinished worksheet; an unknown decision is never approval."""
    if not issue.availability_revision or not issue.rules.revision:
        raise DiscoveryError("Observation has no revision; run analyze before creating a review.")
    return ReviewRecord(
        review_version=1,
        issue_key=issue.key,
        github_issue_id=issue.github_id,
        observed_at=issue.checked.astimezone(UTC).isoformat(),
        policy_revision=issue.rules.revision,
        availability_revision=issue.availability_revision,
        intent="unknown",
        participation=Participation(basis="unknown", sources=[], reason=""),
        ai_use=AIUse(scope="unknown", basis="unknown", sources=[], reason=""),
        discussion_note="",
        manual_source_note="",
        problem="",
        design="",
        regression_test="",
    ).model_dump()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def parse_review(raw: bytes) -> ReviewRecord:
    if not isinstance(raw, bytes) or len(raw) > MAX_REVIEW_BYTES:
        raise DiscoveryError("Local review must be a UTF-8 JSON file of at most 65536 bytes.")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        return ReviewRecord.model_validate(data)
    except ValidationError as exc:
        # Only schema-owned field names go into the error; extra keys/actual inputs are private.
        allowed = (
            set(ReviewRecord.model_fields)
            | set(Participation.model_fields)
            | set(AIUse.model_fields)
        )
        fields = sorted(
            {
                ".".join(str(p) for p in e["loc"] if isinstance(p, str) and p in allowed)
                for e in exc.errors(include_input=False, include_url=False)
            }
        )
        detail = ", ".join(filter(None, fields))
        raise DiscoveryError(
            f"Invalid review fields{': ' + detail if detail else ''}. Use a fresh review template."
        ) from None
    except (UnicodeError, ValueError, RecursionError):
        raise DiscoveryError(
            "Invalid review JSON. Use UTF-8, unique keys and a fresh review template."
        ) from None


def _current(issue, review, now):
    if issue.rules.ai == "prohibited":
        quotes = "".join(
            f'\n  "{quote.text}" ({quote.source})' for quote in issue.rules.ai_quotes if quote.ban
        )
        raise DiscoveryError("Observed project policy indicates AI use is prohibited." + quotes)
    if issue.rules.participation_signal == "prohibited":
        raise DiscoveryError("The observed contribution guide prohibits external submissions.")
    if issue.availability == "occupied" and issue.assignees and not issue.assigned_to_me:
        raise DiscoveryError(
            "Issue is occupied: it has an assignee. If that is you, name yourself with "
            "`oss --login YOUR_LOGIN prepare ...` or OSS_LOGIN."
        )
    if issue.availability in {"closed", "occupied", "unavailable"}:
        raise DiscoveryError(f"Issue is {issue.availability}.")
    if (
        review.issue_key != issue.key
        or issue.github_id is None
        or review.github_issue_id != issue.github_id
    ):
        raise DiscoveryError(
            "Review does not identify the same public issue by repository, number and numeric ID."
        )
    if not issue.rules.revision or review.policy_revision != issue.rules.revision:
        raise DiscoveryError("The policy revision changed; create and review a current template.")
    if (
        not issue.availability_revision
        or review.availability_revision != issue.availability_revision
    ):
        raise DiscoveryError("Issue activity changed; create and review a current template.")
    try:
        observed = datetime.fromisoformat(review.observed_at)
        valid = (
            "T" in review.observed_at
            and observed.utcoffset() == timedelta(0)
            and observed <= issue.checked <= now
            and now - observed < FRESH_FOR
        )
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid:
        raise DiscoveryError("Invalid, future, or expired observation time. Review a new template.")


def _source_kinds(issue, refs, manual_note):
    if not refs or len(set(refs)) != len(refs):
        raise DiscoveryError("List distinct sources for both participation and AI policy.")
    kinds = set()
    comments = {item.id: item for item in issue.comment_sources}
    for ref in refs:
        if ref == "manual" and manual_note.strip():
            kinds.add("manual")
        elif ref == "manual:invitation" and manual_note.strip():
            kinds.add("manual_invitation")
        elif ref == "issue":
            kinds.add("issue")
        elif ref.startswith("policy:") and ref[7:] in issue.rules.document_digests:
            kinds.add("policy")
        elif ref.startswith("label:") and ref[6:] in issue.labels:
            kinds.add("label")
        elif re.fullmatch(r"comment:[1-9][0-9]{0,18}", ref) and (c := comments.get(int(ref[8:]))):
            kinds.add("comment")
            if c.association in {"OWNER", "MEMBER", "COLLABORATOR"} and c.is_bot is False:
                kinds.add("associated_comment")
        else:
            raise DiscoveryError(
                "Unknown source or missing manual_source_note. Check current sources in analyze."
            )
    if not kinds.intersection({"policy", "manual"}):
        raise DiscoveryError(
            "A project policy or documented manual source is required; issue activity alone is not a rule."
        )
    return kinds


def prepare_reviewed(issue: Issue, raw: bytes, *, now: datetime | None = None) -> dict:
    review = parse_review(raw)
    _current(issue, review, now or datetime.now(UTC))
    if review.intent == "unknown" or review.ai_use.scope == "unknown":
        raise DiscoveryError("Choose a local planning intent and the actual intended AI use.")
    if review.participation.basis in {"unknown", "ineligible"}:
        raise DiscoveryError("External participation is unresolved or not eligible for this issue.")
    if review.ai_use.basis in {"unknown", "not_allowed"}:
        raise DiscoveryError("The declared AI use is unresolved or not allowed.")
    for name, value in (
        ("problem", review.problem),
        ("design", review.design),
        ("regression_test", review.regression_test),
        ("participation.reason", review.participation.reason),
        ("ai_use.reason", review.ai_use.reason),
    ):
        if not value.strip():
            raise DiscoveryError(f"Complete {name} in your own local review.")
    participation = _source_kinds(issue, review.participation.sources, review.manual_source_note)
    ai = _source_kinds(issue, review.ai_use.sources, review.manual_source_note)
    explicit = review.participation.basis == "explicit_invitation"
    if "manual_invitation" in ai or ("manual_invitation" in participation and not explicit):
        raise DiscoveryError(
            "Use manual:invitation only for a separately reviewed issue invitation."
        )
    invitation = sorted(
        label
        for kind, label in {
            "associated_comment": "observed_associated_comment",
            "label": "observed_label",
            "manual_invitation": "self_reported",
        }.items()
        if explicit and kind in participation
    )
    if explicit and not invitation:
        raise DiscoveryError(
            "Cite a current scoped invitation: associated comment, policy-backed label, or "
            "manual:invitation with the separately checked invitation in manual_source_note."
        )
    manual_policy = "manual" in participation | ai
    if issue.rules.coverage_limited and not manual_policy:
        raise DiscoveryError(
            "Policy coverage is incomplete. Document the relevant manual source or keep this as a worksheet."
        )
    if issue.availability == "check discussion" and not review.discussion_note.strip():
        raise DiscoveryError(
            "Check ambiguous discussion and links; record the basis in discussion_note."
        )
    canonical = json.dumps(
        review.model_dump(), ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    # Notes, project text, user-supplied source references and identifiers never enter the handoff.
    return {
        "schema_version": 2,
        "issue_url": f"https://github.com/{repository(issue.repo)}/issues/{issue.number}",
        "checked_at": issue.checked.isoformat(),
        "availability": issue.availability,
        "policy_signal": issue.rules.ai,
        "participation_signal": issue.rules.participation_signal,
        "policy_revision": issue.rules.revision,
        "availability_revision": issue.availability_revision,
        "policy_coverage_limited": issue.rules.coverage_limited,
        "review_digest": hashlib.sha256(canonical).hexdigest(),
        "intent": review.intent,
        "participant_role": "external_contributor",
        "participation_basis": review.participation.basis,
        "ai_scope": review.ai_use.scope,
        "ai_basis": review.ai_use.basis,
        "manual_sources_self_reported": manual_policy or "self_reported" in invitation,
        "invitation_evidence": invitation,
        "discussion_reviewed_by_operator": bool(review.discussion_note.strip()),
        "related_pr_numbers": [p.number for p in issue.linked_pulls],
        "problem_signals": issue.problem.model_dump(),
        "scores": issue.scores.model_dump(),
        "comment_count": issue.comments,
        "tests_directory_found": issue.rules.test_directory,
        "testing_guidance_found": issue.rules.requires_tests,
        "handling": "Local planning only. Operator-declared judgments are not independently verified, "
        "do not confer maintainer consent, and do not authorize external actions.",
    }
