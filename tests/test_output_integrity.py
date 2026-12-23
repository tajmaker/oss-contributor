"""The local publish boundary is shared by prepare and export; no real GitHub writes."""

import errno
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from oss_contributor import cli


def test_encoding_failure_leaves_destination_absent(tmp_path):
    dest = tmp_path / "handoff.json"
    with pytest.raises(UnicodeEncodeError):
        cli.output("broken \ud800", dest)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file-size limit")
def test_write_limit_during_real_export_leaves_no_partial_output(upstream, run, tmp_path):
    # Limit the subprocess only; its SQLite cache was already created successfully.
    run("scan", "--repo", "example/project")
    dest = tmp_path / "history.json"
    script = """
import resource, signal, sys
from oss_contributor.cli import app
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (32, 32))
app()
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            "--db",
            str(tmp_path / "cache.db"),
            "export",
            "--out",
            str(dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1 and "Error:" in result.stderr
    assert not dest.exists()
    assert set(p.name for p in tmp_path.iterdir()) == {"cache.db"}


def test_interruption_before_publication_removes_staging(monkeypatch, tmp_path):
    def interrupt(_fd):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "fsync", interrupt)
    with pytest.raises(KeyboardInterrupt):
        cli.output("complete text", tmp_path / "handoff.json")
    assert list(tmp_path.iterdir()) == []


def test_unsupported_publication_fails_without_fallback(monkeypatch, run, tmp_path):
    dest = tmp_path / "history.json"

    def unsupported(*args, **kwargs):
        raise OSError(errno.EOPNOTSUPP, "hard links unavailable")

    monkeypatch.setattr(os, "link", unsupported)
    assert "hard link" in run("export", "--out", str(dest), ok=False).lower()
    assert not dest.exists()
    assert set(p.name for p in tmp_path.iterdir()) == {"cache.db"}


@pytest.mark.parametrize("target_exists", [False, True])
def test_existing_or_dangling_symlink_is_never_replaced(tmp_path, target_exists):
    target = tmp_path / "target"
    if target_exists:
        target.write_text("unchanged", encoding="utf-8")
    dest = tmp_path / "handoff.json"
    try:
        dest.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks unavailable on this machine: {exc}")
    # Windows may return a device-namespace path for this symlink. Compare the
    # original link value instead of its platform-dependent spelling.
    original_link = dest.readlink()
    with pytest.raises(FileExistsError):
        cli.output("must not write", dest)
    assert dest.is_symlink() and dest.readlink() == original_link
    assert target.exists() == target_exists
    if target_exists:
        assert target.read_text(encoding="utf-8") == "unchanged"


def test_competing_writers_publish_one_complete_file(tmp_path):
    dest = tmp_path / "history.json"
    barrier = Barrier(2)

    def write(text):
        barrier.wait(timeout=10)
        try:
            cli.output(text, dest)
        except FileExistsError:
            return None
        return text

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [text for text in pool.map(write, ("A" * 10000, "B" * 20000)) if text]
    assert len(winners) == 1 and dest.read_text(encoding="utf-8") == winners[0] + "\n"
    assert list(tmp_path.iterdir()) == [dest]


def test_competing_destination_at_publish_boundary_wins(monkeypatch, tmp_path):
    dest = tmp_path / "history.json"
    link = os.link

    def publish(source, target):
        assert Path(source).read_text(encoding="utf-8") == "staged value\n"
        assert not target.exists()
        target.write_bytes(b"other writer")
        return link(source, target)

    monkeypatch.setattr(os, "link", publish)
    with pytest.raises(FileExistsError):
        cli.output("staged value", dest)
    assert dest.read_bytes() == b"other writer"
    assert list(tmp_path.iterdir()) == [dest]
