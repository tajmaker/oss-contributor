import sqlite3
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime, timedelta
from heapq import nsmallest
from pathlib import Path

from .analysis import Issue
from .github import DiscoveryError

FRESH_FOR = timedelta(days=7)


@contextmanager
def database(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.name == ".oss":
        # The default folder may stand in another project's checkout: keep it out of commits.
        with suppress(OSError), open(path.parent / ".gitignore", "x", encoding="ascii") as file:
            file.write("*\n")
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
        return conn.executemany(
            """
            INSERT INTO issues(repo, number, checked, record) VALUES (?, ?, ?, ?)
            ON CONFLICT(repo, number) DO UPDATE SET checked=excluded.checked, record=excluded.record
            WHERE excluded.checked > issues.checked OR excluded.record = issues.record
        """,
            [(v.repo, v.number, v.checked.isoformat(), v.model_dump_json()) for v in issues],
        ).rowcount


def find(conn, repo, number):
    row = conn.execute(
        "SELECT record FROM issues WHERE repo=? AND number=?", (repo, number)
    ).fetchone()
    return Issue.model_validate_json(row[0]) if row else None


def get(conn, repo, number):
    issue = find(conn, repo, number)
    if issue is None:
        raise DiscoveryError("Issue is not cached. Run scan or analyze first.")
    return issue


def cached_open(conn, repo):
    rows = conn.execute("SELECT record FROM issues WHERE repo=? ORDER BY checked, number", (repo,))
    for (record,) in rows:
        issue = Issue.model_validate_json(record)
        if issue.state in {"open", "unavailable"}:
            yield issue


def is_stale(issue, now):
    return now - issue.checked >= FRESH_FOR


def ranked(conn, *, include_inactive=False, limit=None):
    now = datetime.now(UTC)
    issues = (
        Issue.model_validate_json(row[0]) for row in conn.execute("SELECT record FROM issues")
    )
    if not include_inactive:
        issues = (i for i in issues if i.state == "open" and not is_stale(i, now))
    priority = {
        "no conflict found": 0,
        "check discussion": 1,
        "occupied": 2,
        "closed": 3,
        "unavailable": 4,
    }

    def order(i):
        return (
            i.rules.ai == "prohibited" or i.rules.participation_signal == "prohibited",
            is_stale(i, now),
            priority[i.availability],
            -i.scores.total,
            i.repo,
            i.number,
        )

    # Export needs the whole ranking; list only retains the best K records.
    return sorted(issues, key=order) if limit is None else nsmallest(limit, issues, key=order)
