"""Avoid fetching GitHub evidence when an output destination cannot be used."""

import json

import httpx
import pytest
from conftest import KEY, ROOT
from typer.testing import CliRunner

from oss_contributor import cli, storage


@pytest.mark.parametrize("command", ["review-template", "prepare"])
@pytest.mark.parametrize("rate_limited", [False, True])
def test_existing_destination_needs_no_github_requests(
    upstream, run, reviewed_file, tmp_path, command, rate_limited
):
    initial = json.loads(run("analyze", KEY))
    before = run("inspect", KEY)
    args = reviewed_file(initial) if command == "prepare" else ()
    destination = tmp_path / "review-or-packet.json"
    destination.write_bytes(b"existing bytes")
    upstream.requests.clear()
    if rate_limited:
        upstream.extra_routes[ROOT] = httpx.Response(429, headers={"Retry-After": "3600"})
    result = run(command, KEY, *args, "--out", str(destination), ok=False)
    assert destination.read_bytes() == b"existing bytes"
    assert not upstream.requests, f"{len(upstream.requests)} unnecessary GETs: {result}"
    assert "exists" in result.lower() and "fresh" in result.lower()
    assert run("inspect", KEY) == before


@pytest.mark.parametrize("command", ["review-template", "prepare"])
@pytest.mark.parametrize("target_exists", [False, True])
def test_destination_symlink_needs_no_github_requests(
    upstream, run, reviewed_file, tmp_path, command, target_exists
):
    initial = json.loads(run("analyze", KEY))
    args = reviewed_file(initial) if command == "prepare" else ()
    destination = tmp_path / "review-or-packet.json"
    target = tmp_path / "not-created.json"
    if target_exists:
        target.write_bytes(b"target")
    try:
        destination.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlink unavailable: {exc}")
    link = destination.readlink()
    upstream.requests.clear()
    result = run(command, KEY, *args, "--out", str(destination), ok=False)
    assert destination.is_symlink() and destination.readlink() == link
    assert target.exists() == target_exists
    if target_exists:
        assert target.read_bytes() == b"target"
    assert not upstream.requests
    assert "exists" in result.lower()


@pytest.mark.parametrize("command", ["review-template", "prepare"])
@pytest.mark.parametrize("parent_is_file", [False, True])
def test_invalid_output_parent_needs_no_github_requests(
    upstream, run, reviewed_file, tmp_path, command, parent_is_file
):
    initial = json.loads(run("analyze", KEY))
    args = reviewed_file(initial) if command == "prepare" else ()
    parent = tmp_path / "missing-directory"
    if parent_is_file:
        parent.write_bytes(b"regular file")
    upstream.requests.clear()
    result = run(command, KEY, *args, "--out", str(parent / "output.json"), ok=False)
    assert not upstream.requests
    assert "directory" in result.lower()
    if parent_is_file:
        assert parent.read_bytes() == b"regular file"
    else:
        assert not parent.exists()


def test_existing_export_path_fails_before_loading_cached_ranking(monkeypatch, run, tmp_path):
    destination = tmp_path / "history.json"
    destination.write_bytes(b"existing bytes")

    def unexpected(*args, **kwargs):
        pytest.fail("an existing export target does not need the cached ranking")

    monkeypatch.setattr(storage, "ranked", unexpected)
    result = run("export", "--out", str(destination), ok=False)
    assert "exists" in result.lower() and "fresh" in result.lower()
    assert destination.read_bytes() == b"existing bytes"


def test_first_review_template_creates_default_database_parent(upstream, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OSS_DB", raising=False)
    result = CliRunner().invoke(cli.app, ["review-template", KEY, "--out", ".oss/review.json"])
    assert result.exit_code == 0, (result.output, result.exception)
    assert (tmp_path / ".oss" / "discovery.sqlite3").exists()
    assert json.loads((tmp_path / ".oss" / "review.json").read_text("utf-8"))["issue_key"] == KEY


@pytest.mark.parametrize("command", ["review-template", "prepare"])
def test_fresh_path_preserves_rate_limit_error(upstream, run, reviewed_file, tmp_path, command):
    initial = json.loads(run("analyze", KEY))
    args = reviewed_file(initial) if command == "prepare" else ()
    destination = tmp_path / "fresh.json"
    upstream.requests.clear()
    upstream.extra_routes[ROOT] = httpx.Response(429, headers={"Retry-After": "3600"})
    result = run(command, KEY, *args, "--out", str(destination), ok=False)
    assert "rate limit" in result.lower() and len(upstream.requests) == 1
    assert not destination.exists()


def test_destination_created_during_refresh_is_preserved(monkeypatch, upstream, run, tmp_path):
    destination = tmp_path / "racing-writer.json"
    refresh = cli.refresh

    def refresh_with_other_writer(*args):
        issue = refresh(*args)
        destination.write_bytes(b"other writer")
        return issue

    monkeypatch.setattr(cli, "refresh", refresh_with_other_writer)
    result = run("review-template", KEY, "--out", str(destination), ok=False)
    assert "exists" in result.lower()
    assert destination.read_bytes() == b"other writer"
    assert not list(tmp_path.glob(".oss-output-*.tmp"))
