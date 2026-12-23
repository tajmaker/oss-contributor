"""Immutable source pointers for operator review; never project permission."""

import json

import pytest
from conftest import DATE, KEY

from oss_contributor.analysis import Issue


def comment(**extra):
    return {
        "event": "commented",
        "id": 23,
        "created_at": DATE,
        "user": {"login": "sensitive-login", "type": "User"},
        "author_association": "MEMBER",
        "body": "sensitive-comment-text",
        **extra,
    }


def test_provenance_omits_prose_and_external_reference_identity(upstream, run):
    upstream.raw.update(id=272, comments=1)
    upstream.events = [
        comment(),
        {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "number": 87,
                    "repository_url": "https://api.github.com/repos/hidden/team",
                    "pull_request": {},
                    "user": {"login": "hidden-login"},
                }
            },
        },
    ]
    report = run("analyze", KEY)
    record = json.loads(report)
    assert record["github_id"] == 272
    assert record["comment_sources"] == [{"id": 23, "association": "MEMBER", "is_bot": False}]
    assert record["unresolved_link"]
    for sensitive in ("sensitive-login", "sensitive-comment-text", "hidden/team", "hidden-login"):
        assert sensitive not in report
    # Legacy records have no citable comment identities even when their count is nonzero.
    record.pop("github_id")
    record.pop("comment_sources")
    old = Issue.model_validate(record)
    assert old.github_id is None and old.comment_sources == []


def test_author_not_actor_is_source_of_bot_metadata(upstream, run):
    upstream.events = [
        comment(
            id=4,
            user={"type": "User", "login": "app[bot]"},
            actor={"type": "User", "login": "admin"},
        ),
        comment(
            id=7,
            user=None,
            actor={"type": "User", "login": "admin"},
            author_association="a-future-value",
        ),
        comment(id=None),
    ]
    upstream.raw["comments"] = 3
    sources = json.loads(run("analyze", KEY))["comment_sources"]
    assert sources == [
        {"id": 4, "association": "MEMBER", "is_bot": True},
        {"id": 7, "association": "UNKNOWN", "is_bot": None},
    ]


def test_role_and_label_id_and_issue_id_invalidate_revision(upstream, run):
    upstream.raw.update(id=272, labels=[{"id": 11, "name": "accepted"}], comments=1)
    upstream.events = [comment()]

    def revision():
        return json.loads(run("analyze", KEY))["availability_revision"]

    revisions = [revision()]
    upstream.events[0]["author_association"] = "NONE"
    revisions.append(revision())
    upstream.raw["labels"][0]["id"] = 12
    revisions.append(revision())
    upstream.raw["id"] = 273
    revisions.append(revision())
    assert len(set(revisions)) == 4


@pytest.mark.parametrize(
    "bad",
    [
        {"id": True},
        {"issue_url": "https://api.github.com/repos/private/other/issues/7"},
        {"html_url": "https://github.com/example/project/issues/8#issuecomment-23"},
        {"url": "https://api.github.com/repos/example/project/issues/comments/8"},
    ],
)
def test_invalid_comment_reference_refused(upstream, run, bad):
    upstream.events = [comment(**bad)]
    assert "Invalid GitHub timeline" in run("analyze", KEY, ok=False)


def test_duplicated_comment_identity_refused(upstream, run):
    upstream.events = [comment(), comment(author_association="NONE")]
    assert "Invalid GitHub timeline" in run("analyze", KEY, ok=False)


@pytest.mark.parametrize(
    ("user", "actor", "expected"),
    [
        ({"type": "User", "login": "writer"}, {"type": "Bot", "login": "editor[bot]"}, True),
        ({"type": "Bot", "login": "writer[bot]"}, {"type": "User", "login": "editor"}, False),
        (None, {"type": "User", "login": "writer"}, True),
    ],
)
def test_claim_follows_comment_author_then_actor(upstream, run, user, actor, expected):
    upstream.raw["comments"] = 1
    upstream.events = [comment(user=user, actor=actor, body="I will take this.")]
    assert json.loads(run("analyze", KEY))["claim_signal"] is expected
