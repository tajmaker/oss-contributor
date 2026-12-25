import json

import pytest
from conftest import DATE, KEY, ROOT


def linked_pull(state, merged=None):
    return {
        "event": "cross-referenced",
        "source": {
            "issue": {
                "repository_url": "https://api.github.com" + ROOT,
                "number": 12,
                "state": state,
                "pull_request": {"merged_at": merged},
            }
        },
    }


def analyze(run, *options):
    return json.loads(run(*options, "analyze", KEY))


def test_merged_mention_needs_a_look_and_an_explanation(upstream, run, reviewed_file):
    upstream.events = [linked_pull("closed", DATE)]
    record = analyze(run)
    assert record["availability"] == "check discussion"
    refused = run("prepare", KEY, *reviewed_file(record, discussion_note=""), ok=False)
    assert "discussion_note" in refused
    packet = json.loads(run("prepare", KEY, *reviewed_file(record)))
    assert packet["related_pr_numbers"] == [12]


@pytest.mark.parametrize(
    "options,assignees,availability",
    [
        ((), ["me"], "occupied"),
        (("--login", "someone"), ["me"], "occupied"),
        (("--login", ""), ["me"], "occupied"),
        (("--login", "ME"), ["me"], "no conflict found"),
        (("--login", "@me"), ["Me"], "no conflict found"),
        (("--login", "me"), ["me", "someone"], "check discussion"),
        (("--login", "me"), [], "no conflict found"),
    ],
)
def test_own_assignment_is_not_competition(upstream, run, options, assignees, availability):
    upstream.raw["assignees"] = [{"login": login} for login in assignees]
    assert analyze(run, *options)["availability"] == availability
    # The cached observation keeps the answer for list, inspect and export.
    assert json.loads(run("inspect", KEY))["availability"] == availability


def test_scan_and_prepare_know_the_assignee(upstream, run, reviewed_file, monkeypatch):
    upstream.raw["assignees"] = [{"login": "me"}]
    review = reviewed_file(analyze(run))
    assert "--login" in run("prepare", KEY, *review, ok=False)
    monkeypatch.setenv("OSS_LOGIN", "me")
    run("scan", "--repo", "example/project")
    assert json.loads(run("inspect", KEY))["availability"] == "no conflict found"
    assert json.loads(run("prepare", KEY, *review))["availability"] == "no conflict found"


def test_open_pull_still_blocks_the_assignee(upstream, run):
    upstream.raw["assignees"] = [{"login": "me"}]
    upstream.events = [linked_pull("open")]
    assert analyze(run, "--login", "me")["availability"] == "occupied"
