import subprocess

import pytest

from oss_contributor import storage


def test_default_folder_stays_out_of_git(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    with storage.database(tmp_path / ".oss" / "discovery.sqlite3"):
        pass
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=tmp_path,
        capture_output=True,
        check=True,
    )
    assert status.stdout == b""


def test_existing_gitignore_is_kept(tmp_path):
    ignore = tmp_path / ".oss" / ".gitignore"
    ignore.parent.mkdir()
    ignore.write_text("mine\n")
    with storage.database(tmp_path / ".oss" / "discovery.sqlite3"):
        pass
    assert ignore.read_text() == "mine\n"


@pytest.mark.parametrize("folder", ["data", "."])
def test_folders_chosen_by_the_user_get_no_gitignore(tmp_path, folder):
    with storage.database(tmp_path / folder / "cache.db"):
        pass
    assert not list(tmp_path.rglob(".gitignore"))
