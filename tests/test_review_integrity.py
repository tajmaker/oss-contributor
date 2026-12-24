import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest
from conftest import DATE, KEY
from rich.text import Text
from typer.testing import CliRunner

from oss_contributor import cli, discovery, storage
from oss_contributor.analysis import Issue
from oss_contributor.github import DiscoveryError
from oss_contributor.review import MAX_REVIEW_BYTES, review_template


def test_permissive_signal_is_not_operator_review(upstream, run, reviewed_file, tmp_path):
    upstream.files["AI_POLICY.md"] = "AI-assisted contributions are permitted."
    draft = tmp_path / "draft.json"
    run("review-template", KEY, "--out", str(draft))
    record = json.loads(run("inspect", KEY))
    assert record["rules"]["ai"] == "permitted"
    worksheet = json.loads(draft.read_bytes())
    assert worksheet["intent"] == "unknown" and worksheet["github_issue_id"] == 7007
    assert worksheet["policy_revision"] == record["rules"]["revision"]
    assert worksheet["availability_revision"] == record["availability_revision"]
    assert "planning intent" in run("prepare", KEY, "--review-file", str(draft), ok=False)
    flags = reviewed_file(record)
    assert json.loads(run("prepare", KEY, *flags))["ai_basis"] == "explicitly_allowed"
    # Even with no competing work, a different task needs a fresh review.
    upstream.raw["body"] = "The reporter changed the requested behavior."
    assert "activity changed" in run("prepare", KEY, *flags, ok=False)


def test_ambiguous_review_bound_to_snapshot_not_boolean(upstream, run, tmp_path, reviewed_file):
    event = {"id": 3, "event": "commented", "body": "I will take this.", "created_at": DATE}
    upstream.events = [event]
    record = json.loads(run("analyze", KEY))
    flags = reviewed_file(record)
    revision = record["availability_revision"]
    assert json.loads(run("prepare", KEY, *flags))["availability_revision"] == revision

    # Editing an existing claim changes neither the issue's comment count nor the
    # classification. It must still invalidate the earlier operator review.
    event["body"] = "I will take this. The replacement is ready for review."
    output = tmp_path / "handoff.json"
    assert "activity changed" in run("prepare", KEY, *flags, "--out", str(output), ok=False)
    assert not output.exists()
    assert json.loads(run("inspect", KEY))["availability_revision"] != revision


def test_prepare_stops_when_later_refresh_won(upstream, run, tmp_path, monkeypatch, reviewed_file):
    record = json.loads(run("analyze", KEY))
    original = discovery.observe

    def finish_old_read(*args):
        old = original(*args)
        # A second connection completes a later-started refresh after the old
        # network read but before the old process writes its observation.
        newer = old.model_copy(
            update={"state": "closed", "checked": old.checked + timedelta(seconds=1)}
        )
        with storage.database(tmp_path / "cache.db") as other:
            storage.save(other, [newer])
        return old

    monkeypatch.setattr(discovery, "observe", finish_old_read)
    output = tmp_path / "handoff.json"
    assert "newer observation" in run(
        "prepare", KEY, *reviewed_file(record), "--out", str(output), ok=False
    )
    assert not output.exists()
    assert json.loads(run("inspect", KEY))["state"] == "closed"


def test_legacy_observation_remains_readable_not_eligible(upstream, run):
    record = json.loads(run("analyze", KEY))
    record.pop("availability_revision", None)
    old = Issue.model_validate(record)
    with pytest.raises(DiscoveryError, match="no revision"):
        review_template(old)


def test_scan_requires_explicit_repository_before_connect(upstream, tmp_path):
    db = tmp_path / "never-created.db"
    result = CliRunner().invoke(cli.app, ["--db", str(db), "scan"])
    # Rich may color the two hyphens separately in CI. Assert the displayed text.
    assert result.exit_code == 2 and "--repo" in Text.from_ansi(result.output).plain
    assert not db.exists()
    assert not upstream.requests


@pytest.mark.parametrize(
    "raw, message",
    [
        (b"\xff", "Invalid review JSON"),
        (b"{", "Invalid review JSON"),
        (b'{"review_version":1,"review_version":1}', "Invalid review JSON"),
        (b'{"review_version":99}', "Invalid review fields"),
        (b" " * (MAX_REVIEW_BYTES + 1), "exceeds 65536 bytes"),
    ],
)
def test_invalid_review_does_not_open_cache_or_fetch(upstream, run, tmp_path, raw, message):
    path = tmp_path / "input.json"
    path.write_bytes(raw)
    output = tmp_path / "handoff.json"
    assert message in run(
        "prepare", KEY, "--review-file", str(path), "--out", str(output), ok=False
    )
    assert not output.exists() and not (tmp_path / "cache.db").exists()
    assert not upstream.requests


def test_legacy_review_flags_rejected_even_with_review_file(upstream, run, reviewed_file):
    flags = reviewed_file(json.loads(run("analyze", KEY)))
    upstream.requests.clear()
    result = run("prepare", KEY, *flags, "--policy-reviewed", ok=False)
    assert "review-template" in result and "legacy review flags" in result
    assert not upstream.requests


def test_review_cannot_direct_fetch_to_another_repository(upstream, run, reviewed_file):
    record = json.loads(run("analyze", KEY))
    flags = reviewed_file(record, issue_key="somewhere/private#42")
    upstream.requests.clear()
    assert "same public issue" in run("prepare", KEY, *flags, ok=False)
    assert upstream.requests
    assert all("somewhere/private" not in request.url.path for request in upstream.requests)


def test_review_template_and_packet_do_not_replace_existing_output(
    upstream, run, tmp_path, reviewed_file
):
    path = tmp_path / "exists.json"
    path.write_text("original", encoding="utf-8")
    result = run("review-template", KEY, "--out", str(path), ok=False)
    assert "Output path already exists" in result
    assert path.read_text(encoding="utf-8") == "original"
    assert not upstream.requests
    assert "Issue is not cached" in run("inspect", KEY, ok=False)

    # Seed the review with a successful refresh, not the blocked template.
    record = json.loads(run("analyze", KEY))
    before = run("inspect", KEY)
    flags = reviewed_file(record)
    upstream.requests.clear()
    result = run("prepare", KEY, *flags, "--out", str(path), ok=False)
    assert "Output path already exists" in result
    assert path.read_text(encoding="utf-8") == "original"
    assert not upstream.requests
    assert run("inspect", KEY) == before


def test_review_template_can_return_unapproved_json_on_stdout(upstream, run):
    draft = json.loads(run("review-template", KEY))
    assert draft["participation"]["basis"] == draft["ai_use"]["basis"] == "unknown"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO is a POSIX filesystem feature")
def test_review_refuses_fifo_without_waiting_for_writer(tmp_path):
    fifo = tmp_path / "input.fifo"
    os.mkfifo(fifo)
    db = tmp_path / "cache.db"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from oss_contributor.cli import app; app()",
            "--db",
            str(db),
            "prepare",
            KEY,
            "--review-file",
            str(fifo),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 1 and "local file" in result.stderr
    assert not db.exists()
