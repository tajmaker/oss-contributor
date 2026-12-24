"""Explicit prospective work in a visible comment is a discussion cue only."""

import json

import pytest
from conftest import DATE, KEY

from oss_contributor import analysis

USER = {"login": "contributor", "type": "User"}


def observe_comment(upstream, run, body, user=USER, **event_fields):
    upstream.raw["comments"] = 1
    upstream.events = [
        {
            "event": "commented",
            "id": 5,
            "created_at": DATE,
            "body": body,
            "user": user,
            **event_fields,
        }
    ]
    return json.loads(run("analyze", KEY))


@pytest.mark.parametrize(
    "body",
    [
        "I'd like to work on this one.\n\nThe cause is in the resize handler.",
        "I’d like to work on this one.",
        "I would like to work on this issue.",
        "I'd like to fix this bug.",
        "I'd like to take this issue.",
        "I'd like to work on it.",
        "```md\nnot a claim\n```\n\nI'd like to work on this one.",
    ],
)
def test_prospective_work_intent(upstream, run, body):
    result = observe_comment(upstream, run, body)
    assert result["availability"] == "check discussion"
    assert result["claim_signal"]
    assert result["comment_work_intent"]
    assert not result["issue_author_pr_offer"]
    assert USER["login"] not in json.dumps(result)


@pytest.mark.parametrize(
    "body",
    [
        "I'd like to work on this one?",
        "I'd like to work on this one, but I can't.",
        "I'd like to work on this one. I won't.",
        "I'd like to work on this one.\nBut I cannot.",
        "I would not like to work on this issue.",
        "I'd like to work on another issue.",
        "Examples:\nI'd like to work on this one.",
        "> I'd like to work on this one.",
        "    I'd like to work on this one.",
        "- [ ] I'd like to work on this one.",
        "`I'd like to work on this one.`",
        "```md\nI'd like to work on this one.\n```",
        "````md\n```\nI'd like to work on this one.\n````",
        "<!--\nI'd like to work on this one.\n-->",
        "<blockquote><pre>\nI'd like to work on this one.\n</pre></blockquote>",
        "<script>\nI'd like to work on this one.\n</script>",
        "<template>\nI'd like to work on this one.\n</template>",
    ],
)
def test_ambiguous_or_hidden_work_intent(upstream, run, body):
    result = observe_comment(upstream, run, body)
    assert result["availability"] == "no conflict found"
    assert not result["comment_work_intent"]


@pytest.mark.parametrize(
    "user",
    [
        None,
        {},
        {"login": "contributor"},
        {"login": "bot", "type": "Bot"},
        {"login": "robot[bot]", "type": "User"},
        {"login": "", "type": "User"},
    ],
)
def test_no_new_signal_without_confirmed_comment_author(upstream, run, user):
    result = observe_comment(upstream, run, "I'd like to work on this one.", user, actor=USER)
    assert result["availability"] == "no conflict found"
    assert not result["comment_work_intent"]


def test_work_intent_revision_and_review_gate(upstream, run, reviewed_file, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "comment_offers_work", lambda *args: False)
        prior = observe_comment(upstream, run, "I'd like to work on this one.")
    review = reviewed_file(prior, discussion_note="")
    updated = json.loads(run("analyze", KEY))
    assert updated["availability_revision"] != prior["availability_revision"]
    assert "Issue activity changed" in run("prepare", KEY, *review, ok=False)
    assert "discussion_note" in run(
        "prepare", KEY, *reviewed_file(updated, discussion_note=""), ok=False
    )
    assert json.loads(run("prepare", KEY, *reviewed_file(updated)))["availability"] == (
        "check discussion"
    )


def test_legacy_claim_preserved(upstream, run):
    result = observe_comment(upstream, run, "I will fix this.", {})
    assert result["claim_signal"]
    assert not result["comment_work_intent"]
    assert result["availability"] == "check discussion"


def test_work_intent_does_not_override_occupied(upstream, run):
    upstream.raw["assignees"] = [{"login": "developer"}]
    result = observe_comment(upstream, run, "I'd like to work on this one.")
    assert result["comment_work_intent"]
    assert result["availability"] == "occupied"


def test_old_cache_default_no_work_intent(upstream, run):
    result = observe_comment(upstream, run, "I will fix this.")
    result.pop("comment_work_intent")
    assert not analysis.Issue.model_validate(result).comment_work_intent
