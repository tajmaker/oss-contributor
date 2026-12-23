import json

import httpx
import pytest
from conftest import DATE, KEY, ROOT


@pytest.mark.parametrize(
    "change",
    [
        {"number": 8},
        {"number": True},
        {"state": "unavailable"},
        {"url": "https://api.github.com/repos/other/project/issues/7"},
        {"labels": [{"name": 4}]},
        {"assignees": [{"login": None}]},
        {"comments": True},
        {"reactions": {"+1": -1}},
        {"updated_at": "2026-11-12T09:00:00"},
    ],
)
def test_malformed_issue_does_not_replace_cached_evidence(upstream, run, change):
    before = json.loads(run("analyze", KEY))
    upstream.raw.update(change)
    assert "Invalid GitHub issue evidence" in run("analyze", KEY, ok=False)
    assert json.loads(run("inspect", KEY)) == before


@pytest.mark.parametrize(
    "event",
    [
        {"event": False},
        {"event": "commented", "actor": False, "created_at": DATE, "body": "I will take this."},
        {
            "event": "commented",
            "user": {"login": None},
            "created_at": DATE,
            "body": "I will take this.",
        },
        {"event": "commented", "created_at": DATE, "body": 7},
        {"event": "commented", "created_at": "yesterday", "body": "test"},
        {"event": "cross-referenced", "source": "invalid"},
    ],
)
def test_malformed_timeline_cannot_create_handoff(upstream, run, tmp_path, event):
    before = json.loads(run("analyze", KEY))
    upstream.events = [event]
    output = tmp_path / "handoff.json"
    result = run(
        "prepare",
        KEY,
        "--policy-reviewed",
        "--policy-revision",
        before["rules"]["revision"],
        "--availability-revision",
        before["availability_revision"],
        "--out",
        str(output),
        ok=False,
    )
    assert "Invalid GitHub timeline evidence" in result
    assert not output.exists()
    assert json.loads(run("inspect", KEY)) == before


def test_scan_isolates_malformed_repository_metadata(upstream, run):
    upstream.extra_routes["/repos/example/bad"] = httpx.Response(
        200, json={**upstream.metadata, "language": {"wrong": "type"}}
    )
    result = run(
        "scan",
        "--repo",
        "example/bad",
        "--repo",
        "example/project",
        "--language",
        "Python",
        ok=False,
    )
    assert "Invalid GitHub repository metadata for example/bad" in result
    assert "example/project: 1 observed" in result
    assert not any(req.url.path.startswith("/repos/example/bad/") for req in upstream.requests)


def test_closed_issue_in_open_listing_does_not_clear_cached_observation(upstream, run):
    before = json.loads(run("analyze", KEY))
    upstream.extra_routes[f"{ROOT}/issues"] = httpx.Response(
        200, json=[{**upstream.raw, "state": "closed"}]
    )
    result = run("scan", "--repo", "example/project", ok=False)
    assert "Invalid GitHub issue evidence" in result
    assert json.loads(run("inspect", KEY)) == before


def test_direct_refresh_for_cached_number_rejects_unrelated_response(upstream, run):
    before = json.loads(run("analyze", KEY))
    upstream.extra_routes[f"{ROOT}/issues"] = httpx.Response(200, json=[])
    upstream.raw.update(number=8, state="closed")
    assert "Invalid GitHub issue evidence" in run("scan", "--repo", "example/project", ok=False)
    assert json.loads(run("inspect", KEY)) == before
    assert "not cached" in run("inspect", "example/project#8", ok=False)


def test_pull_details_must_match_referenced_pull(upstream, run):
    upstream.events = [
        {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "repository_url": "https://api.github.com" + ROOT,
                    "state": "closed",
                    "number": 11,
                    "pull_request": {},
                }
            },
        }
    ]
    upstream.pulls[11] = {"state": "closed", "number": 12, "merged_at": None}
    assert "Invalid GitHub timeline evidence" in run("analyze", KEY, ok=False)


def test_redacted_cross_reference_is_not_no_conflict(upstream, run):
    upstream.events = [{"event": "cross-referenced", "source": None}]
    assert json.loads(run("analyze", KEY))["availability"] == "check discussion"


def test_timeline_with_fewer_comments_than_reported_requires_review(upstream, run):
    upstream.raw["comments"] = 2
    upstream.events = [{"event": "commented", "created_at": DATE, "body": "Thanks."}]
    incomplete = json.loads(run("analyze", KEY))
    assert incomplete["timeline_incomplete"] and incomplete["availability"] == "check discussion"

    # More recent comments than the issue summary reports are still evidence.
    upstream.raw["comments"] = 0
    complete = json.loads(run("analyze", KEY))
    assert not complete["timeline_incomplete"] and complete["availability"] == "no conflict found"
