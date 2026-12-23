"""Local record integrity; cases model an external contributor, not trusted attestations."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from oss_contributor.analysis import Issue, ProblemSignals, Scores
from oss_contributor.github import DiscoveryError
from oss_contributor.policies import Rules
from oss_contributor.review import prepare_reviewed, review_template

NOW = datetime(2026, 1, 20, 12, tzinfo=UTC)


@pytest.fixture
def observed():
    return Issue(
        repo="team/project",
        number=3,
        github_id=33,
        title="Example",
        state="open",
        labels=["patch welcome"],
        assignees=[],
        comments=0,
        last_comment=None,
        claim_signal=False,
        linked_pulls=[],
        unresolved_link=False,
        updated=NOW,
        checked=NOW,
        availability_revision="a" * 64,
        rules=Rules(
            license="MIT",
            files=["CONTRIBUTING.md"],
            ai="unknown",
            ai_sources=[],
            test_directory=False,
            requires_tests=False,
            unread_files=[],
            signoff_mentioned=False,
            cla_mentioned=False,
            revision="b" * 64,
            document_digests={"CONTRIBUTING.md": "6" * 64},
        ),
        scores=Scores(approachability=0, reproducibility=0, demand=0, testability=0),
        problem=ProblemSignals(
            kind="unspecified",
            reproduction_steps_mentioned=False,
            code_example_found=False,
            expected_behavior_mentioned=False,
            actual_behavior_mentioned=False,
        ),
    )


def honest(issue):
    record = review_template(issue)
    record.update(
        intent="local_patch_plan",
        problem="Объяснение, not for export",
        design="Project decision",
        regression_test="Failing example",
    )
    record["participation"].update(
        basis="project_open",
        sources=["policy:CONTRIBUTING.md"],
        reason="Guide welcomes external contributors.",
    )
    record["ai_use"].update(
        scope="analysis_and_code",
        basis="no_restriction_found",
        sources=["policy:CONTRIBUTING.md"],
        reason="Reviewed this specific use.",
    )
    return record


def run(issue, record):
    return prepare_reviewed(issue, json.dumps(record).encode(), now=NOW)


def test_template_is_not_a_ready_packet(observed):
    with pytest.raises(DiscoveryError):
        run(observed, review_template(observed))


def test_valid_review_keeps_all_free_text_local(observed):
    record = honest(observed)
    packet = run(observed, record)
    assert packet["schema_version"] == 2
    assert packet["issue_url"] == "https://github.com/team/project/issues/3"
    assert len(packet["review_digest"]) == 64
    dumped = json.dumps(packet)
    for value in [
        record["problem"],
        record["design"],
        record["regression_test"],
        record["ai_use"]["reason"],
        "CONTRIBUTING.md",
    ]:
        assert json.dumps(value) not in dumped
    record["design"] += "!"
    assert run(observed, record)["review_digest"] != packet["review_digest"]


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("github_issue_id", True),
        ("github_issue_id", 34),
        ("issue_key", "team/repo#3"),
        ("review_version", True),
        ("review_version", 2),
        ("policy_revision", "d" * 64),
        ("availability_revision", "e" * 64),
        ("observed_at", (NOW + timedelta(seconds=1)).isoformat()),
        ("observed_at", (NOW - timedelta(days=7)).isoformat()),
        ("observed_at", "2026-01-20T12:00:00"),
        ("intent", "publish"),
        ("design", "   "),
        ("regression_test", []),
        ("problem", "a" * 2001),
    ],
)
def test_refuse_invalid_or_expired_review(observed, field, bad):
    record = honest(observed)
    record[field] = bad
    with pytest.raises(DiscoveryError):
        run(observed, record)


@pytest.mark.parametrize(
    "source", ["issue", "policy:missing.md", "comment:999", "https://outside.test", "manual"]
)
def test_no_unverified_or_unanchored_policy_basis(observed, source):
    record = honest(observed)
    record["ai_use"]["sources"] = [source]
    with pytest.raises(DiscoveryError):
        run(observed, record)


def test_manual_rechecked_coverage_is_only_self_reported(observed):
    observed.rules.coverage_limited = True
    record = honest(observed)
    with pytest.raises(DiscoveryError):
        run(observed, record)
    record["manual_source_note"] = "I checked the missing external policy directly."
    record["ai_use"]["sources"].append("manual")
    packet = run(observed, record)
    assert packet["manual_sources_self_reported"] is True
    assert record["manual_source_note"] not in json.dumps(packet)


def test_associated_comment_or_scoped_label_for_invitation(observed):
    from oss_contributor.analysis import CommentSource

    record = honest(observed)
    record["participation"]["basis"] = "explicit_invitation"
    with pytest.raises(DiscoveryError):
        run(observed, record)
    observed.comment_sources = [CommentSource(id=5, association="CONTRIBUTOR", is_bot=False)]
    record["participation"]["sources"].append("comment:5")
    with pytest.raises(DiscoveryError):
        run(observed, record)
    observed.comment_sources = [CommentSource(id=5, association="MEMBER", is_bot=True)]
    with pytest.raises(DiscoveryError):
        run(observed, record)
    observed.comment_sources = [CommentSource(id=5, association="MEMBER", is_bot=False)]
    assert run(observed, record)["schema_version"] == 2
    record["participation"]["sources"][-1] = "label:patch welcome"
    assert run(observed, record)["schema_version"] == 2


def test_unresolved_or_prohibited_cannot_be_overridden(observed):
    for section, value in [("participation", "ineligible"), ("ai_use", "not_allowed")]:
        record = honest(observed)
        record[section]["basis"] = value
        with pytest.raises(DiscoveryError):
            run(observed, record)
    observed.rules.ai = "prohibited"
    with pytest.raises(DiscoveryError):
        run(observed, honest(observed))


def test_duplicate_keys_extra_fields_oversize_and_private_error(observed):
    good = json.dumps(honest(observed))
    raw_errors = [
        good.replace('"review_version":', '"review_version":2,"review_version":').encode(),
        good.replace('"reason":', '"reason":"private secret","reason":').encode(),
        good.replace('"problem"', '"private secret":42,"problem"').encode(),
        (b"x" * 65537),
        b"\xff",
        (b"[" * 10000),
    ]
    for raw in raw_errors:
        with pytest.raises(DiscoveryError) as exc:
            prepare_reviewed(observed, raw, now=NOW)
        assert "private secret" not in str(exc.value)


def test_utf8_from_windows_editor_keeps_same_digest(observed):
    record = honest(observed)
    plain = json.dumps(record, ensure_ascii=False).encode("utf-8")
    with_bom = b"\xef\xbb\xbf" + plain
    assert prepare_reviewed(observed, plain, now=NOW) == prepare_reviewed(
        observed, with_bom, now=NOW
    )


def test_legacy_missing_stable_id_only_supports_inspection(observed):
    observed.github_id = None
    template = review_template(observed)
    assert template["github_issue_id"] is None
    with pytest.raises(DiscoveryError, match="numeric ID"):
        run(observed, honest(observed))


def test_scope_and_role_cannot_silently_expand(observed):
    record = honest(observed)
    record["participation"]["role"] = "maintainer"
    with pytest.raises(DiscoveryError):
        run(observed, record)
    del record["participation"]["role"]
    record["ai_use"]["scope"] = "write public comment"
    with pytest.raises(DiscoveryError):
        run(observed, record)


def test_one_active_comment_does_not_establish_permission(observed):
    observed.claim_signal = True
    record = honest(observed)
    with pytest.raises(DiscoveryError, match="discussion_note"):
        run(observed, record)
    record["discussion_note"] = "Reviewed a completed prior attempt and the follow-up."
    assert run(observed, record)["discussion_reviewed_by_operator"]


def test_no_data_and_an_honest_uncertainty_still_have_a_worksheet(observed):
    observed.rules.document_digests = {}
    record = honest(observed)
    with pytest.raises(DiscoveryError):
        run(observed, record)
    template = review_template(observed)
    assert template["participation"]["basis"] == "unknown"
    template["participation"]["basis"] = "ineligible"
    assert template["ai_use"]["basis"] == "unknown"
    with pytest.raises(DiscoveryError):
        run(observed, template)


def test_manual_policy_and_manual_invitation_are_distinct(observed):
    record = honest(observed)
    record["participation"].update(basis="explicit_invitation", sources=["manual"])
    record["manual_source_note"] = "I read an offsite contribution guide."
    with pytest.raises(DiscoveryError, match="invitation"):
        run(observed, record)
    record["manual_source_note"] += " Separately I checked a current invitation for this issue."
    record["participation"]["sources"] = ["manual:invitation"]
    with pytest.raises(DiscoveryError, match="policy"):
        run(observed, record)
    record["participation"]["sources"].append("manual")
    packet = run(observed, record)
    assert packet["invitation_evidence"] == ["self_reported"]
    assert packet["manual_sources_self_reported"] is True
