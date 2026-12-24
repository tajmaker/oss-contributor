"""Author tree/ref URLs are discussion cues, not verified competing patches."""

import json

import pytest
from conftest import DATE, KEY

from oss_contributor import analysis

AUTHOR = {"login": "contributor", "type": "User"}
URL = "https://github.com/contributor/project/tree/fix/report"


def observe_issue(upstream, run, body, user=AUTHOR):
    upstream.raw.update(body=body, user=user)
    return json.loads(run("analyze", KEY))


def observe_comment(upstream, run, body, user=AUTHOR, **fields):
    upstream.raw["comments"] = 1
    upstream.events = [
        {
            "event": "commented",
            "id": 8,
            "created_at": DATE,
            "body": body,
            "user": user,
            **fields,
        }
    ]
    return json.loads(run("analyze", KEY))


@pytest.mark.parametrize(
    "body",
    [
        "Since PRs are restricted, I prepared the fix on a fork branch: " + URL,
        "I have a reproduction on my fork: " + URL,
        URL,
        URL.replace("contributor/project", "Contributor/Project"),
    ],
)
def test_issue_branch_is_advisory(upstream, run, body):
    result = observe_issue(upstream, run, body)
    assert result["availability"] == "check discussion"
    assert result["issue_author_branch_reference"]
    assert not result["comment_author_branch_reference"]
    assert not result["claim_signal"]
    assert not result["linked_pulls"]
    assert "contributor" not in json.dumps(result)
    assert all(r.url.path.startswith("/repos/example/project") for r in upstream.requests)


def test_comment_branch_from_author_not_actor(upstream, run):
    result = observe_comment(
        upstream,
        run,
        "I tested a local patch in my fork: " + URL,
        actor={"login": "other", "type": "User"},
    )
    assert result["availability"] == "check discussion"
    assert result["comment_author_branch_reference"]
    assert not result["issue_author_branch_reference"]
    assert not result["claim_signal"]
    assert "contributor" not in json.dumps(result)


@pytest.mark.parametrize(
    "body",
    [
        URL.replace("github.com", "github.com.evil.example"),
        URL.replace("github.com", "evil.example@github.com"),
        URL.replace("github.com", "github.com:443"),
        URL.replace("https:", "http:"),
        URL.replace("contributor/", "other/"),
        URL.replace("project/", "another/"),
        URL.replace("/tree/", "/blob/"),
        URL.replace("/tree/", "/TREE/"),
        URL.replace("/tree/", "/compare/main..."),
        URL.replace("/fix/report", "/"),
        URL + "/",
        URL + "/../main",
        URL + "/%2e%2e",
        URL + "?target=main",
        URL + "#anchor",
        "https://other.example/?destination=" + URL,
        "[example](" + URL + ")",
        "[" + URL + "](https://other.example)",
        "![image](" + URL + ")",
        "> " + URL,
        "- " + URL,
        "    " + URL,
        "Examples:\n" + URL,
        "`" + URL + "`",
        "Here is code: `" + URL + "`",
        "```text\n" + URL + "\n```",
        "<!--\n" + URL + "\n-->",
        "<blockquote><pre>\n" + URL + "\n</pre></blockquote>",
        "<script>\n" + URL + "\n</script>",
        "<div hidden>\n\n" + URL + "\n\n</div>",
        '<a href="' + URL + '">link</a>',
    ],
)
def test_non_evidence(upstream, run, body):
    result = observe_issue(upstream, run, body)
    assert not result["issue_author_branch_reference"]
    assert result["availability"] == "no conflict found"


@pytest.mark.parametrize(
    "author",
    [
        None,
        {},
        {"login": "contributor"},
        {"login": "contributor", "type": "Bot"},
        {"login": "other", "type": "User"},
    ],
)
def test_unknown_author_not_attributed(upstream, run, author):
    result = observe_comment(upstream, run, URL, user=author, actor=AUTHOR)
    assert not result["comment_author_branch_reference"]
    assert result["availability"] == "no conflict found"


def test_upstream_owner_link_not_evidence(upstream, run):
    author = {"login": "example", "type": "User"}
    result = observe_issue(upstream, run, URL.replace("contributor", "example"), author)
    assert not result["issue_author_branch_reference"]


@pytest.mark.parametrize("comment", [False, True])
def test_revision_and_gate(upstream, run, reviewed_file, monkeypatch, comment):
    observe = observe_comment if comment else observe_issue
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "author_references_tree", lambda *args: False)
        prior = observe(upstream, run, URL)
        review = reviewed_file(prior, discussion_note="")
    current = json.loads(run("analyze", KEY))
    assert current["availability_revision"] != prior["availability_revision"]
    assert current["scores"] == prior["scores"]
    assert current["rules"]["revision"] == prior["rules"]["revision"]
    assert "Issue activity changed" in run("prepare", KEY, *review, ok=False)
    assert "discussion_note" in run(
        "prepare", KEY, *reviewed_file(current, discussion_note=""), ok=False
    )
    assert json.loads(run("prepare", KEY, *reviewed_file(current)))["availability"] == (
        "check discussion"
    )


def test_negative_revision_unchanged(upstream, run, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "author_references_tree", lambda *args: False)
        prior = observe_issue(upstream, run, "No tree URL here.")
    current = json.loads(run("analyze", KEY))
    assert current["availability_revision"] == prior["availability_revision"]


def test_occupied_and_legacy_defaults(upstream, run):
    upstream.raw["assignees"] = [{"login": "developer"}]
    result = observe_issue(upstream, run, URL)
    assert result["issue_author_branch_reference"]
    assert result["availability"] == "occupied"
    result.pop("issue_author_branch_reference")
    result.pop("comment_author_branch_reference")
    record = analysis.Issue.model_validate(result)
    assert not record.issue_author_branch_reference
    assert not record.comment_author_branch_reference


def test_new_evidence_invalidates_review_even_with_legacy_claim(upstream, run, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "author_references_tree", lambda *args: False)
        prior = observe_comment(upstream, run, "I will fix this. " + URL)
    current = json.loads(run("analyze", KEY))
    assert prior["claim_signal"] and current["claim_signal"]
    assert prior["availability"] == current["availability"] == "check discussion"
    assert current["comment_author_branch_reference"]
    assert prior["availability_revision"] != current["availability_revision"]


def test_author_change_invalidates_reference(upstream, run):
    before = observe_issue(upstream, run, URL)
    after = observe_issue(upstream, run, URL, {"login": "another", "type": "User"})
    assert before["availability_revision"] != after["availability_revision"]
    assert not after["issue_author_branch_reference"]


def test_body_limit():
    assert not analysis.author_references_tree("a" * 65537 + " " + URL, AUTHOR, "example/project")


@pytest.mark.parametrize(
    "later",
    [
        "The change ignores pseudo-filenames like `<stdin>`.",
        "```python\nassert guess_filename(b'<stdin>') is None\n```",
        "<div>Additional details</div>",
    ],
)
def test_later_markup_does_not_hide_earlier_visible_comment(upstream, run, later):
    body = "I have a fix on my fork, since PRs are restricted: " + URL + "\n\n" + later
    result = observe_comment(upstream, run, body)
    assert result["availability"] == "check discussion"
    assert result["comment_author_branch_reference"]


def test_unknown_html_before_candidate_still_excludes_it(upstream, run):
    body = "<div hidden>\n\nI have a fix on my fork: " + URL + "\n\n</div>"
    result = observe_comment(upstream, run, body)
    assert result["availability"] == "no conflict found"
    assert not result["comment_author_branch_reference"]
