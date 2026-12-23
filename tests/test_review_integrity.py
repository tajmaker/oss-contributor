import json
from datetime import timedelta

import pytest
from conftest import DATE, KEY
from typer.testing import CliRunner

from oss_contributor import cli, discovery, storage
from oss_contributor.analysis import Issue
from oss_contributor.github import DiscoveryError


def reviewed(record):
    return ("--policy-reviewed", "--policy-revision", record["rules"]["revision"])


def test_permissive_signal_is_not_operator_review(upstream, run):
    upstream.files["AI_POLICY.md"] = "AI-assisted contributions are permitted."
    record = json.loads(run("analyze", KEY))
    assert record["rules"]["ai"] == "permitted"
    assert "--policy-reviewed" in run("prepare", KEY, ok=False)
    assert "--availability-revision" in run("prepare", KEY, *reviewed(record), ok=False)
    flags = (*reviewed(record), "--availability-revision", record["availability_revision"])
    assert json.loads(run("prepare", KEY, *flags))["policy_reviewed_by_operator"]
    # Even with no competing work, a different task needs a fresh review.
    upstream.raw["body"] = "The reporter changed the requested behavior."
    assert "activity changed" in run("prepare", KEY, *flags, ok=False)


def test_ambiguous_review_bound_to_snapshot_not_boolean(upstream, run, tmp_path):
    event = {"id": 3, "event": "commented", "body": "I will take this.", "created_at": DATE}
    upstream.events = [event]
    record = json.loads(run("analyze", KEY))
    flags = (*reviewed(record), "--availability-reviewed")
    assert "--availability-revision" in run("prepare", KEY, *flags, ok=False)
    revision = record["availability_revision"]
    assert (
        json.loads(run("prepare", KEY, *flags, "--availability-revision", revision))[
            "availability_revision"
        ]
        == revision
    )

    # Editing an existing claim changes neither the issue's comment count nor the
    # classification. It must still invalidate the earlier operator review.
    event["body"] = "I will take this. The replacement is ready for review."
    output = tmp_path / "handoff.json"
    assert "activity changed" in run(
        "prepare", KEY, *flags, "--availability-revision", revision, "--out", str(output), ok=False
    )
    assert not output.exists()
    assert json.loads(run("inspect", KEY))["availability_revision"] != revision


def test_prepare_stops_when_later_refresh_won(upstream, run, tmp_path, monkeypatch):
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
        "prepare", KEY, *reviewed(record), "--out", str(output), ok=False
    )
    assert not output.exists()
    assert json.loads(run("inspect", KEY))["state"] == "closed"


def test_legacy_observation_remains_readable_not_eligible(upstream, run):
    record = json.loads(run("analyze", KEY))
    record.pop("availability_revision", None)
    old = Issue.model_validate(record)
    with pytest.raises(DiscoveryError, match="refresh"):
        discovery.handoff(old, True, False, record["rules"]["revision"])


def test_scan_requires_explicit_repository_before_connect(upstream, tmp_path):
    db = tmp_path / "never-created.db"
    result = CliRunner().invoke(cli.app, ["--db", str(db), "scan"])
    assert result.exit_code == 2 and "--repo" in result.output
    assert not db.exists()
    assert not upstream.requests
