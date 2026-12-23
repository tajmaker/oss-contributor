"""Issue author's explicit PR offer is a discussion cue, not a claim or permission."""

import json

import pytest
from conftest import KEY

BODY = (
    "### Minimal reproducer\n\n"
    "```python\nprint('example')\n```\n\n"
    "### Proposed fix\n\n"
    "1. Handle bracketed IPv6 literals.\n"
    "2. Normalize the scheme.\n\n"
    "Happy to open a PR with this fix and unit tests if that sounds good.\n"
)
HUMAN = {"login": "reporter", "type": "User"}


def test_conditional_author_offer_requires_discussion(upstream, run, reviewed_file):
    upstream.raw.update(body=BODY, user=HUMAN)
    record = json.loads(run("analyze", KEY))
    assert record["availability"] == "check discussion", record
    assert record["claim_signal"] and record["issue_author_pr_offer"]
    assert record["comments"] == 0 and not record["comment_sources"]
    assert HUMAN["login"] not in json.dumps(record)
    assert "discussion_note" in run(
        "prepare", KEY, *reviewed_file(record, discussion_note=""), ok=False
    )
    assert json.loads(run("prepare", KEY, *reviewed_file(record)))["availability"] == (
        "check discussion"
    )


@pytest.mark.parametrize(
    "offer",
    [
        "I'll open a PR if this approach is accepted.",
        "I will submit a pull request.",
        "I’m happy to create a PR.",
        "I'd be happy to send a pull request.",
        "I can open a PR if needed.",
    ],
)
def test_explicit_author_offer(upstream, run, offer):
    upstream.raw.update(body=offer, user=HUMAN)
    record = json.loads(run("analyze", KEY))
    assert record["issue_author_pr_offer"]
    assert record["availability"] == "check discussion"


@pytest.mark.parametrize(
    "body",
    [
        "I propose a fix. A PR would be welcome.",
        "Could someone open a PR?",
        "The proposed fix is to normalize the URI.",
        "Happy to help!",
        "Do not open a PR before getting approval.",
        "> Happy to open a PR if that sounds good.",
        "> Example quote\nHappy to open a PR if that sounds good.",
        "```md\nHappy to open a PR.\n```",
        "~~~markdown\nHappy to open a PR.\n~~~",
        "````md\n```\nHappy to open a PR.\n````",
        "```md\nHappy to open a PR.",
        "<!--\nHappy to open a PR.\n-->",
        "<!--\nHappy to open a PR.",
        "<pre>\nHappy to open a PR.\n</pre>",
        "<blockquote>\nHappy to open a PR.\n</blockquote>",
        "`Happy to open a PR`",
        "    Happy to open a PR.",
        "- [ ] I will open a PR",
        "Examples:\nHappy to open a PR.",
    ],
)
def test_non_offer_issue_text(upstream, run, body):
    upstream.raw.update(body=body, user=HUMAN)
    record = json.loads(run("analyze", KEY))
    assert not record["issue_author_pr_offer"]
    assert not record["claim_signal"]
    assert record["availability"] == "no conflict found"


@pytest.mark.parametrize(
    "author",
    [
        None,
        {},
        {"login": "reporter"},
        {"login": "tracker", "type": "Bot"},
        {"login": "tracker[bot]", "type": "User"},
        {"type": "User", "login": ""},
        {"type": "User", "login": 7},
    ],
)
def test_offer_requires_non_bot_user_metadata(upstream, run, author):
    upstream.raw.update(body=BODY, user=author)
    record = json.loads(run("analyze", KEY))
    assert not record["issue_author_pr_offer"]
    assert record["availability"] == "no conflict found"


def test_new_observation_invalidates_prior_review(upstream, run, reviewed_file):
    upstream.raw.update(body=BODY, user=None)
    prior = json.loads(run("analyze", KEY))
    review = reviewed_file(prior, discussion_note="")
    assert prior["availability"] == "no conflict found"
    upstream.raw["user"] = HUMAN
    current = json.loads(run("analyze", KEY))
    assert current["availability_revision"] != prior["availability_revision"]
    assert "Issue activity changed" in run("prepare", KEY, *review, ok=False)


def test_old_cache_default_no_offer(upstream, run):
    from oss_contributor.analysis import Issue

    record = json.loads(run("analyze", KEY))
    record.pop("issue_author_pr_offer")
    assert not Issue.model_validate(record).issue_author_pr_offer


def test_offer_after_code_and_quotes(upstream, run):
    upstream.raw.update(
        body="> Quote\n\n```md\nNot an offer\n```\n\nI will open a PR.",
        user=HUMAN,
    )
    record = json.loads(run("analyze", KEY))
    assert record["issue_author_pr_offer"]


def test_non_offer_revision_unchanged_by_author_metadata(upstream, run):
    upstream.raw.update(body="A possible fix is to normalize the URI.", user=None)
    prior = json.loads(run("analyze", KEY))
    upstream.raw["user"] = HUMAN
    current = json.loads(run("analyze", KEY))
    assert not current["issue_author_pr_offer"]
    assert current["availability_revision"] == prior["availability_revision"]


def test_offer_does_not_override_occupied(upstream, run):
    upstream.raw.update(body=BODY, user=HUMAN, assignees=[{"login": "developer"}])
    record = json.loads(run("analyze", KEY))
    assert record["issue_author_pr_offer"] and record["claim_signal"]
    assert record["availability"] == "occupied"


def test_comment_claim_distinct_from_offer(upstream, run):
    from conftest import DATE

    upstream.raw.update(body="A proposed fix.", user=HUMAN, comments=1)
    upstream.events = [{"event": "commented", "body": "I will fix this.", "created_at": DATE}]
    record = json.loads(run("analyze", KEY))
    assert record["claim_signal"] and not record["issue_author_pr_offer"]
    assert record["availability"] == "check discussion"


@pytest.mark.parametrize(
    "body",
    [
        "<blockquote>\n<blockquote>\ntext\n</blockquote>\n\nHappy to open a PR.\n</blockquote>",
        '<script type="text/plain">\n\nHappy to open a PR.\n</script>',
        "<style>\n\nHappy to open a PR.\n</style>",
        "Happy to open a PR? [yes/no]",
        "I can open a PR, but I will not do so.",
        "I can open a PR, but I won't.",
        "Happy to open a PR [yes/no]",
        "<pre><code>\ntext\n</code>\n\nHappy to open a PR.\n</pre>",
        "<blockquote><pre>\ntext\n</blockquote>\n\nHappy to open a PR.",
        "<SCRIPT>\n\nHappy to open a PR.",
        '<blockquote title="</blockquote>">\n\nHappy to open a PR.\n</blockquote>',
        '<pre title="unterminated\n\nHappy to open a PR.',
    ],
)
def test_nested_hidden_question_and_revoked_offer(upstream, run, body):
    upstream.raw.update(body=body, user=HUMAN)
    record = json.loads(run("analyze", KEY))
    assert not record["issue_author_pr_offer"]
    assert record["availability"] == "no conflict found"


def test_real_offer_after_complete_nested_quote(upstream, run):
    upstream.raw.update(
        body="<blockquote>\n<blockquote>\ntext\n</blockquote>\n</blockquote>\n\n"
        "Happy to open a PR, but only if that sounds good.",
        user=HUMAN,
    )
    assert json.loads(run("analyze", KEY))["issue_author_pr_offer"]
