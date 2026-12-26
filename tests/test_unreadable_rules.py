"""A failed read is named with its reason and never sounds like "no rules"."""

import json
from hashlib import sha256

import httpx
import pytest
from conftest import KEY, ROOT

TREE = f"{ROOT}/git/trees/main"
OWNER = "/repos/example/.github"
REPOSITORY = "https://github.com/example/project"


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("oss_contributor.github.time.sleep", lambda _: None)


def words(text):
    return " ".join(text.split())


def no_answer(request):
    raise httpx.ReadTimeout("timed out", request=request)


@pytest.fixture(
    params=[
        (httpx.Response(502), "HTTP 502"),
        (httpx.Response(200, json={"tree": "?"}), "unexpected response"),
        (httpx.Response(200, text="<html>"), "unexpected response"),
        (None, "network failure"),
    ],
    ids=["status", "shape", "not-json", "timeout"],
)
def broken_list(upstream, monkeypatch, request):
    """The list of files fails; everything else works. Returns the reason."""
    response, reason = request.param
    respond = upstream.respond
    monkeypatch.setattr(
        upstream,
        "respond",
        lambda r: respond(r) if r.url.path != TREE else response or no_answer(r),
    )
    return reason


def test_unread_file_list_is_not_reported_as_no_rules(broken_list, run):
    text = words(run("analyze", KEY, "--text", ok=False))
    assert f"AI rules: not known. The project's files could not be read ({broken_list})" in text
    assert "Run analyze again" in text
    assert f"{REPOSITORY} (its files were not read by oss)" in text
    assert "none found" not in text
    # The part about the issue is still useful, and the record keeps the reason.
    assert "Is it free?" in text
    assert json.loads(run("inspect", KEY))["rules"]["files_error"] == broken_list
    assert words(run("inspect", KEY, "--text")) == text


def test_review_needs_a_read_file_list(broken_list, run, reviewed_file, upstream, monkeypatch):
    assert f"({broken_list})" in run("review-template", KEY, ok=False)
    # A form made while the rules were readable does not pass either.
    with monkeypatch.context() as patch:
        patch.setattr(upstream, "respond", type(upstream).respond.__get__(upstream))
        form = reviewed_file(json.loads(run("analyze", KEY)))
        assert json.loads(run("prepare", KEY, *form))
    assert f"({broken_list})" in run("prepare", KEY, *form, ok=False)


def test_scan_reports_an_unread_file_list_and_keeps_earlier_rules(upstream, run):
    upstream.files["AI_POLICY.md"] = "AI-assisted contributions are prohibited."
    run("scan", "--repo", "example/project")
    before = run("export")
    upstream.extra_routes[TREE] = httpx.Response(502)
    assert "could not be read (HTTP 502)" in run("scan", "--repo", "example/project", ok=False)
    assert json.loads(run("export")) == json.loads(before)
    del upstream.extra_routes[TREE]
    assert "1 observed" in run("scan", "--repo", "example/project")


def test_file_that_failed_to_load_is_shown_with_the_reason(upstream, run):
    blob = sha256(b".github/CONTRIBUTING.md").hexdigest()[:40]
    upstream.extra_routes[f"{ROOT}/git/blobs/{blob}"] = httpx.Response(503)
    record = json.loads(run("analyze", KEY))
    assert record["rules"]["read_errors"] == {".github/CONTRIBUTING.md": "HTTP 503"}
    text = words(run("inspect", KEY, "--text"))
    assert "AI rules: not known for sure." in text
    assert "/.github/CONTRIBUTING.md (not read by oss: HTTP 503)" in text


def test_partial_file_list_is_shown(upstream, run):
    upstream.tree_truncated = True
    text = words(run("analyze", KEY, "--text"))
    assert f"{REPOSITORY} (not read by oss: GitHub listed only a part of the files)" in text


@pytest.mark.parametrize("status,shown", [(502, True), (404, False)])
def test_failed_read_of_the_shared_guide_is_not_the_same_as_none(upstream, run, status, shown):
    del upstream.files[".github/CONTRIBUTING.md"]
    upstream.extra_routes[OWNER] = httpx.Response(status)
    text = words(run("analyze", KEY, "--text"))
    assert (f"https://github.com/example/.github (not read by oss: HTTP {status})" in text) is shown
    assert ("not known for sure" in text) is shown


def test_shared_guide_that_was_found_but_not_loaded_is_marked(upstream, run):
    del upstream.files[".github/CONTRIBUTING.md"]
    entry = {
        "type": "blob",
        "mode": "100644",
        "path": "CONTRIBUTING.md",
        "sha": "a" * 40,
        "size": 9,
    }
    upstream.extra_routes |= {
        OWNER: httpx.Response(200, json=upstream.metadata),
        f"{OWNER}/git/trees/main": httpx.Response(200, json={"tree": [entry], "truncated": False}),
        f"{OWNER}/git/blobs/{'a' * 40}": httpx.Response(502),
    }
    text = words(run("analyze", KEY, "--text"))
    guide = "https://github.com/example/.github/blob/main/CONTRIBUTING.md"
    assert f"{guide} (not read by oss: failed to load)" in text
