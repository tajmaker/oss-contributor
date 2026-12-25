import json

import httpx
import pytest
from conftest import DATE, KEY, ROOT


@pytest.fixture
def three_issues(upstream, monkeypatch):
    monkeypatch.setattr("oss_contributor.github.time.sleep", lambda _: None)
    listing = [{**upstream.raw, "id": 7000 + n, "number": n} for n in (7, 8, 9)]
    upstream.extra_routes[f"{ROOT}/issues"] = httpx.Response(200, json=listing)
    return upstream


def numbers(run):
    return sorted(record["number"] for record in json.loads(run("export")))


@pytest.mark.parametrize(
    "response,reason",
    [
        (httpx.Response(502), "HTTP 502"),
        (httpx.Response(200, json=[{"event": False}]), "Invalid GitHub timeline evidence"),
    ],
)
def test_one_failed_issue_keeps_the_others(three_issues, run, response, reason):
    three_issues.extra_routes[f"{ROOT}/issues/8/timeline"] = response
    result = run("scan", "--repo", "example/project", ok=False)
    assert "example/project: 2 observed, 1 not read" in result
    assert "example/project#8: " in result and reason in result
    assert numbers(run) == [7, 9]


def test_very_long_discussion_does_not_hide_other_issues(three_issues, run):
    # Every page advertises another one, as for an issue with more than 1,000 events.
    three_issues.extra_routes[f"{ROOT}/issues/8/timeline"] = httpx.Response(
        200,
        json=[{"event": "commented", "body": "Thanks.", "created_at": DATE}],
        headers={"Link": f'<https://api.github.com{ROOT}/issues/8/timeline?page=2>; rel="next"'},
    )
    result = run("scan", "--repo", "example/project", ok=False)
    assert "example/project#8: GitHub pagination limit" in result
    assert numbers(run) == [7, 9]


def test_failed_recheck_of_cached_issue_keeps_new_and_previous_records(three_issues, run):
    before = json.loads(run("analyze", KEY))
    listing = [{**three_issues.raw, "id": 7008, "number": 8}]
    three_issues.extra_routes[f"{ROOT}/issues"] = httpx.Response(200, json=listing)
    three_issues.issue_status = 502
    result = run("scan", "--repo", "example/project", ok=False)
    assert "example/project: 1 observed, 1 not read" in result
    assert numbers(run) == [7, 8]
    assert json.loads(run("inspect", KEY)) == before


def test_exhausted_budget_keeps_issues_already_observed(three_issues, run):
    # Metadata, issue list, policy tree, two policy blobs, then one timeline.
    result = run("scan", "--repo", "example/project", "--request-budget", "6", ok=False)
    assert "budget exhausted" in result and "saved 1 of 3 issues" in result
    assert numbers(run) == [7]
