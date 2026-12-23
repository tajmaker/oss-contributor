"""The human shortlist keeps issue keys and veto states readable at common widths."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import KEY
from rich.console import Console
from rich.text import Text
from typer.testing import CliRunner

from oss_contributor import cli, storage
from oss_contributor.analysis import Issue


def invoke_list(tmp_path, *args, color=False):
    result = CliRunner().invoke(
        cli.app, ["--db", str(tmp_path / "cache.db"), "list", *args], color=color
    )
    assert result.exit_code == 0, result.output
    assert not result.stderr
    return result.stdout


@pytest.mark.parametrize("width", [60, 80, 120])
@pytest.mark.parametrize("color", [False, True])
@pytest.mark.parametrize("long_key", [False, True])
def test_human_shortlist_preserves_keys_and_statuses(
    tmp_path, upstream, run, monkeypatch, width, color, long_key
):
    record = Issue.model_validate_json(run("analyze", KEY))
    repo = "example/demo-project"
    if long_key:
        repo = "a" * 39 + "/" + "b" * 100
    first = record.model_copy(
        update={
            "repo": repo,
            "number": 8,
            "rules": record.rules.model_copy(update={"ai": "review"}),
            "claim_signal": True,
        }
    )
    second = record.model_copy(
        update={
            "repo": repo,
            "number": 7,
            "assignees": ["fixture-user"],
            "rules": record.rules.model_copy(
                update={"ai": "permitted", "participation_signal": "prohibited"}
            ),
        }
    )
    with storage.database(tmp_path / "cache.db") as conn:
        conn.execute("DELETE FROM issues")
        storage.save(conn, [first, second])
    monkeypatch.setattr(
        cli,
        "Console",
        lambda **kwargs: Console(
            width=width,
            force_terminal=color,
            color_system="standard" if color else None,
            **kwargs,
        ),
    )
    output = Text.from_ansi(invoke_list(tmp_path, color=color)).plain
    assert first.key in output and second.key in output
    assert output.index(first.key) < output.index(second.key)
    assert "check discussion" in output and "occupied" in output
    assert "permitted" in output and "prohibited" in output


@pytest.mark.parametrize("color", [False, True])
def test_keys_only_uses_same_ranking_limits_and_history(tmp_path, upstream, run, color):
    latest = Issue.model_validate_json(run("analyze", KEY))
    blocked = latest.model_copy(
        update={
            "number": 8,
            "rules": latest.rules.model_copy(update={"participation_signal": "prohibited"}),
        }
    )
    stale = latest.model_copy(
        update={"number": 9, "checked": datetime.now(UTC) - timedelta(days=8)}
    )
    closed = latest.model_copy(update={"number": 10, "state": "closed"})
    with storage.database(tmp_path / "cache.db") as conn:
        storage.save(conn, [blocked, stale, closed])
    output = invoke_list(tmp_path, "--keys", color=color)
    assert output == f"{KEY}\n{blocked.key}\n"
    assert invoke_list(tmp_path, "--keys", "--limit", "1", color=color) == f"{KEY}\n"
    with storage.database(tmp_path / "cache.db") as conn:
        expected = "".join(
            issue.key + "\n" for issue in storage.ranked(conn, include_inactive=True)
        )
    assert invoke_list(tmp_path, "--keys", "--include-inactive", color=color) == expected


def test_keys_only_empty_cache_has_no_output(tmp_path):
    assert invoke_list(tmp_path, "--keys") == ""


@pytest.mark.parametrize("keys", [False, True])
def test_invalid_cached_issue_key_is_not_printed(tmp_path, upstream, run, keys):
    latest = Issue.model_validate_json(run("analyze", KEY))
    malformed = latest.model_copy(update={"repo": "bad\x1b[31m/project"})
    with storage.database(tmp_path / "cache.db") as conn:
        storage.save(conn, [malformed])
    result = CliRunner().invoke(
        cli.app,
        ["--db", str(tmp_path / "cache.db"), "list", *(["--keys"] if keys else [])],
    )
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "\x1b" not in result.stderr
