import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .analysis import Issue
from .github import DiscoveryError


@contextmanager
def database(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS issues (
                    repo TEXT COLLATE NOCASE NOT NULL,
                    number INTEGER NOT NULL,
                    checked TEXT NOT NULL,
                    record TEXT NOT NULL,
                    PRIMARY KEY(repo, number)
                )
            """)
        yield conn


def save(conn, issues):
    with conn:
        conn.executemany(
            """
            INSERT INTO issues(repo, number, checked, record) VALUES (?, ?, ?, ?)
            ON CONFLICT(repo, number) DO UPDATE SET checked=excluded.checked, record=excluded.record
            WHERE excluded.checked >= issues.checked
        """,
            [(v.repo, v.number, v.checked.isoformat(), v.model_dump_json()) for v in issues],
        )


def get(conn, repo, number):
    row = conn.execute(
        "SELECT record FROM issues WHERE repo=? AND number=?", (repo, number)
    ).fetchone()
    if row is None:
        raise DiscoveryError("Issue is not cached. Run scan or analyze first.")
    return Issue.model_validate_json(row[0])


def ranked(conn):
    issues = [
        Issue.model_validate_json(row[0]) for row in conn.execute("SELECT record FROM issues")
    ]
    priority = {"no conflict found": 0, "check discussion": 1, "occupied": 2, "closed": 3}
    return sorted(
        issues, key=lambda i: (priority[i.availability], -i.scores.total, i.repo, i.number)
    )
