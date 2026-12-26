"""The short answer says what was found and never sounds surer than the evidence."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from conftest import KEY

from oss_contributor import cli, storage
from oss_contributor.analysis import Issue
from oss_contributor.answer import short_answer

ISSUE = "https://github.com/example/project/issues/7"


@pytest.fixture
def issue(upstream, run):
    return Issue.model_validate_json(run("analyze", KEY))


def answer(issue, width=100, rules=None, **changes):
    record = {**issue.model_dump(), **changes}
    record["rules"].update(rules or {})
    return short_answer(Issue.model_validate(record), width=width)


def test_terminal_gets_the_answer_and_a_pipe_keeps_getting_json(upstream, run, monkeypatch):
    record = json.loads(run("analyze", KEY))
    assert json.loads(run("analyze", KEY, "--json"))["key"] == KEY
    text = run("analyze", KEY, "--text")
    assert text.startswith(f"{KEY}: Example | problem\n") and ISSUE in text
    assert run("inspect", KEY, "--text").startswith(f"{KEY}: ")
    assert json.loads(run("inspect", KEY))["title"] == record["title"]

    class Terminal:
        encoding = "utf-8"

        def isatty(self):
            return True

    class System:
        stdout = Terminal()

    monkeypatch.setattr(cli, "sys", System)
    assert run("analyze", KEY).startswith(f"{KEY}: ")
    assert json.loads(run("analyze", KEY, "--json"))["key"] == KEY


def test_nothing_found_is_not_worded_as_permission(issue):
    text = " ".join(answer(issue, rules={"ai": "unknown", "ai_sources": []}).split())
    assert "No sign that it is taken, which is not permission." in text
    assert "none found in the files that were read, which is not permission" in text
    assert "Outside pull requests" not in text


@pytest.mark.parametrize(
    "changes,heading,evidence",
    [
        ({"assignees": ["ana", "bo"]}, "Probably not:", "It is assigned to ana, bo."),
        (
            {"assignees": ["me", "bo"], "assigned_to_me": True},
            "Unclear.",
            "It is assigned to you and 1 more.",
        ),
        (
            {"linked_pulls": [{"number": 12, "state": "open"}]},
            "Probably not:",
            "Open pull request #12 is linked.",
        ),
        (
            {"linked_pulls": [{"number": 12, "state": "merged"}]},
            "Unclear.",
            "It may have fixed only a part.",
        ),
        (
            {"linked_pulls": [{"number": 12, "state": "closed"}]},
            "No sign that it is taken",
            "closed without merging",
        ),
        (
            {"linked_pulls": [{"number": 12, "state": "unknown"}]},
            "Unclear.",
            "its state is unknown",
        ),
        (
            {"claim_signal": True, "labels": ["In Progress"]},
            "Unclear.",
            "It has the label In Progress.",
        ),
        ({"claim_signal": True}, "Unclear.", "A comment sounds like someone is taking it."),
        (
            {"claim_signal": True, "issue_author_pr_offer": True},
            "Unclear.",
            "The author offered to open a pull request.",
        ),
        (
            {"claim_signal": True, "comment_work_intent": True},
            "Unclear.",
            "A commenter would like to work on it.",
        ),
        ({"issue_author_branch_reference": True}, "Unclear.", "The author linked to code"),
        ({"comment_author_branch_reference": True}, "Unclear.", "A commenter linked to code"),
        ({"unresolved_link": True}, "Unclear.", "a link that was not followed"),
        ({"timeline_incomplete": True}, "Unclear.", "Some comments could not be read."),
        ({"state": "closed"}, "The issue is closed.", ""),
        ({"state": "unavailable"}, "The issue was moved, deleted or hidden.", ""),
    ],
)
def test_every_signal_is_explained(issue, changes, heading, evidence):
    text = answer(issue, width=200, **changes)
    assert f"Is it free? {heading}" in text
    assert evidence in text


def test_open_pull_request_can_be_opened(issue):
    text = answer(issue, linked_pulls=[{"number": 12, "state": "open"}])
    assert "https://github.com/example/project/pull/12" in text


@pytest.mark.parametrize(
    "rules,expected",
    [
        ({"ai": "prohibited"}, "a ban on AI-made contributions was found"),
        ({"ai": "permitted"}, "a one-line policy allows AI use"),
        ({"ai": "review", "ai_sources": []}, "none found in the files that were read"),
        (
            {"ai": "review", "ai_sources": [], "unread_files": ["AGENTS.md"]},
            "not known for sure. Some files or links could not be read",
        ),
        # As saved by 0.1.1 after a failed read of the file list.
        ({"ai": "review", "ai_sources": [], "document_digests": {}}, "AI rules: not known."),
        ({"ai": "review", "ai_sources": ["AGENTS.md"]}, "no rule was recognized"),
        ({"participation_signal": "prohibited"}, "the contribution guide refuses them"),
        ({"participation_signal": "review"}, "the rules mention them"),
    ],
)
def test_rules_are_described(issue, rules, expected):
    assert expected in answer(issue, width=200, rules=rules)


@pytest.mark.parametrize(
    "sentences,expected",
    [
        # Valhalla and Xarray accept AI use with conditions.
        (
            ["While we absolutely accept AI usage for Valhalla, we require the following:"],
            "says it accepts AI use, with conditions",
        ),
        (
            [
                "Never post AI comments.",
                "LLM generated contributions are welcome, but review them.",
            ],
            "says it accepts AI use, with conditions",
        ),
        (["AI tools are welcome for translations only."], "No full ban was recognized"),
        (["We do not say that AI tools are allowed."], "No full ban was recognized"),
        # A ban in words that is_ban does not know (openrc), and a partial refusal (Requests).
        (
            ["Use of generative AI/LLMs is strictly forbidden for all contributions to openrc."],
            "some AI use is refused, and it may be all of it",
        ),
        (
            ["Absolutely no unsupervised agentic tools like OpenClaw."],
            "some AI use is refused, and it may be all of it",
        ),
        (["AI use must be disclosed."], "No full ban was recognized"),
    ],
)
def test_heading_of_the_ai_rules_follows_the_quotes(issue, sentences, expected):
    quotes = [{"source": "AI_POLICY.md", "text": text, "ban": False} for text in sentences]
    assert expected in answer(issue, width=200, rules={"ai": "review", "ai_quotes": quotes})


def test_quotes_are_limited_and_their_files_can_be_opened(issue):
    linked = "https://github.com/example/shared/blob/main/AI_POLICY.md"
    quotes = [
        {"source": "docs/AI RULES.md", "text": "AI-generated code is prohibited.", "ban": True},
        {"source": linked, "text": "x " * 150, "ban": False},
        {"source": linked, "text": "Second.", "ban": False},
        {"source": linked, "text": "Third.", "ban": False},
    ]
    copy = "https://github.com/example/project/blob/main/docs/AI%20RULES.md"
    text = answer(
        issue,
        rules={
            "ai": "prohibited",
            "ai_quotes": quotes,
            "document_digests": {"docs/AI RULES.md": "a", copy: "a", linked: "b"},
            "unread_files": ["AGENTS.md"],
            "unchecked_links": [f"https://example.org/ai-policy-{n}" for n in range(5)],
        },
    )
    assert text.index("AI-generated code is prohibited.") < text.index("Second.")
    assert 'x  ..."' in text and "Third." not in text and "1 more in the full record." in text
    assert "https://github.com/example/project/blob/HEAD/docs/AI%20RULES.md\n" in text
    assert copy not in text and f"  {linked}\n" in text
    assert "blob/HEAD/AGENTS.md (not read by oss)" in text
    assert "ai-policy-1 (not read by oss)" in text and "ai-policy-2" not in text
    assert "3 more unread" in text


def test_old_observation_says_so(issue):
    assert "run analyze again" not in answer(issue)
    old = issue.model_copy(update={"checked": datetime.now(UTC) - timedelta(days=8)})
    assert "over a week ago: run analyze again" in short_answer(old)


def test_narrow_terminal_keeps_links_whole(issue):
    text = answer(issue, width=40, title="A long title " * 9)
    assert ISSUE in text
    assert all(
        len(line) <= 40 or "https://" in line or "oss inspect" in line for line in text.splitlines()
    )


@pytest.mark.parametrize("encoding", ["cp1251", "cp866", "ascii", "utf-8"])
def test_redirected_windows_code_page_does_not_break_the_answer(tmp_path, issue, encoding):
    title = "Ошибка \U0001f40d \x1b[31mred\u202e\nnext"
    with storage.database(tmp_path / "pages.db") as conn:
        storage.save(conn, [issue.model_copy(update={"title": title})])
    result = subprocess.run(
        [sys.executable, "-c", "from oss_contributor.cli import app; app()"]
        + ["--db", str(tmp_path / "pages.db"), "inspect", KEY, "--text"],
        env={**os.environ, "PYTHONIOENCODING": encoding},
        capture_output=True,
        check=True,
    )
    first = result.stdout.decode(encoding).splitlines()[0]
    assert first.endswith("next") and "\x1b" not in first and "\u202e" not in first
    assert ("Ошибка" in first) is (encoding != "ascii")
