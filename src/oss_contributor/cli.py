import json
import os
import re
import shutil
import sqlite3
import stat
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, NamedTuple

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from . import storage
from .answer import safe_text, short_answer
from .discovery import refresh, scan_repo, split_key, unread_rules
from .github import (
    DEFAULT_REQUEST_BUDGET,
    DiscoveryError,
    ScanLimit,
    connect,
    repository,
)
from .review import MAX_REVIEW_BYTES, parse_review, prepare_reviewed
from .review import review_template as make_review_template

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
Db = Annotated[Path, typer.Option("--db", envvar="OSS_DB", help="Local SQLite database.")]
Login = Annotated[
    str | None,
    typer.Option(
        "--login",
        envvar="OSS_LOGIN",
        help="Your GitHub login. An issue assigned to you is not reported as occupied.",
    ),
]


class Settings(NamedTuple):
    db: Path
    login: str | None


AsJson = Annotated[
    bool | None,
    typer.Option(
        "--json/--text",
        help="Full JSON record or short answer. By default a terminal gets the short answer; "
        "a pipe or a file gets JSON.",
        show_default=False,
    ),
]


@app.callback()
def main(ctx: typer.Context, db: Db = Path(".oss/discovery.sqlite3"), login: Login = None):
    """Triage public GitHub issues and review contribution evidence locally."""
    ctx.obj = Settings(db, login)


@contextmanager
def session(ctx):
    try:
        with storage.database(ctx.obj.db) as conn:
            yield conn
    except (DiscoveryError, OSError, sqlite3.Error) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    except (ValidationError, ValueError, KeyError, TypeError) as exc:
        typer.echo("Error: unexpected response or invalid stored data.", err=True)
        raise typer.Exit(1) from exc


def report(issue):
    return {
        **issue.model_dump(mode="json"),
        "key": issue.key,
        "availability": issue.availability,
        "score": issue.scores.total,
        "stale": storage.is_stale(issue, datetime.now(UTC)),
    }


def show(issue, as_json):
    stdout = sys.stdout
    if as_json is None:
        as_json = not stdout.isatty()
    if as_json:
        typer.echo(json.dumps(report(issue), indent=2))
        return
    text = short_answer(issue, width=min(shutil.get_terminal_size().columns, 100))
    # A redirected Windows console may use a legacy code page that lacks a title's characters.
    encoding = stdout.encoding or "utf-8"
    typer.echo(text.encode(encoding, "replace").decode(encoding))


def preflight_output(path):
    """Fail early on unusable destinations; output still guards publication races."""
    if path is None:
        return
    try:
        path.lstat()  # Also detects a dangling symlink without following it.
    except (FileNotFoundError, NotADirectoryError):
        if not path.parent.is_dir():
            raise DiscoveryError(
                f"Output parent must be an existing directory: {path.parent}."
            ) from None
    else:
        raise DiscoveryError(
            f"Output path already exists: {path}. Choose a fresh --out path or write to stdout."
        )


def output(value, path):
    if path is None:
        typer.echo(value)
        return

    published = False
    try:
        # A hard link publishes an already complete file without replacing an existing name.
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".oss-output-",
            suffix=".tmp",
            delete_on_close=False,
        ) as staged:
            staged.write(value + "\n")
            staged.flush()
            os.fsync(staged.fileno())
            staged.close()  # Close before linking on Windows; cleanup occurs at context exit.
            try:
                os.link(staged.name, path)
            except FileExistsError:
                raise
            except (OSError, NotImplementedError) as exc:
                raise DiscoveryError(
                    f"Could not create {path} safely: hard link failed ({exc}). "
                    "Use a filesystem with hard-link support or write to stdout."
                ) from exc
            published = True
    except OSError as exc:
        if not published:
            raise
        # The destination is already complete; do not report publication failure or undo it.
        typer.echo(f"Warning: output created, but staging cleanup failed: {exc}", err=True)


class Format(str, Enum):
    json = "json"
    markdown = "markdown"


@app.command()
def scan(
    ctx: typer.Context,
    repo: Annotated[
        list[str], typer.Option(help="Public owner/repo to scan; repeat for multiple.")
    ],
    language: Annotated[list[str] | None, typer.Option(help="Any listed primary language.")] = None,
    label: Annotated[list[str] | None, typer.Option(help="Require all listed labels.")] = None,
    limit: Annotated[int, typer.Option(min=1, help="Maximum issues per repository.")] = 10,
    request_budget: Annotated[
        int, typer.Option(min=1, max=1000, help="Total GitHub request attempts for this scan.")
    ] = DEFAULT_REQUEST_BUDGET,
):
    """Find open issues, inspect project guidance and save observations."""
    with session(ctx) as conn, connect(request_budget=request_budget) as api:
        repos = dict.fromkeys(repository(r) for r in repo)
        languages = {lang.casefold() for lang in language or []}
        failed = False
        for name in repos:
            try:
                count, failures = scan_repo(api, conn, name, languages, label, limit, ctx.obj.login)
            except ScanLimit:
                raise
            except DiscoveryError as exc:
                typer.echo(f"{name}: {exc}", err=True)
                failed = True
            except (ValueError, KeyError, TypeError):
                typer.echo(f"{name}: unexpected response or invalid stored data.", err=True)
                failed = True
            else:
                for failure in failures:
                    typer.echo(failure, err=True)
                failed |= bool(failures)
                skipped = f", {len(failures)} not read" if failures else ""
                typer.echo(f"{name}: {count} observed{skipped}")
        if failed:
            raise typer.Exit(1)


@app.command("list")
def list_issues(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option(min=1)] = 30,
    include_inactive: Annotated[
        bool, typer.Option(help="Include closed, unavailable and stale issues.")
    ] = False,
    keys: Annotated[
        bool, typer.Option(help="Print exact ranked issue keys, one per line.")
    ] = False,
):
    """List cached issues by availability and score."""
    with session(ctx) as conn:
        issues = storage.ranked(conn, include_inactive=include_inactive, limit=limit)
        # Do not print invalid keys or terminal controls from corrupted local data.
        for i in issues:
            split_key(i.key)
        if keys:
            for i in issues:
                typer.echo(i.key)
            return

        headers = ("Issue", "Score", "Availability", "AI policy", "External PRs", "Title")
        now = datetime.now(UTC)
        rows = [
            (
                i.key,
                str(i.scores.total),
                f"{i.availability} (stale)" if storage.is_stale(i, now) else i.availability,
                i.rules.ai,
                i.rules.participation_signal,
                safe_text(i.title),
            )
            for i in issues
        ]
        console = Console(markup=False, highlight=False)
        # Keep the identifier and every decision field intact. The normal table's
        # six columns use two padding cells each and seven border/separator cells.
        widths = [
            max(len(header), max((len(row[n]) for row in rows), default=0))
            for n, header in enumerate(headers[:-1])
        ]
        title_min = 12
        table_min = sum(widths) + title_min + 3 * len(headers) + 1
        if rows and console.width < table_min:
            for key, score, availability, ai, participation, title in rows:
                typer.echo(
                    f"{key}\n"
                    f"  Score: {score} | Availability: {availability}\n"
                    f"  AI policy: {ai} | External PRs: {participation}\n"
                    f"  Title: {title}"
                )
            return

        table = Table()
        for header, width in zip(headers[:-1], widths, strict=True):
            table.add_column(header, min_width=width, no_wrap=True)
        table.add_column(headers[-1], min_width=title_min)
        for row in rows:
            table.add_row(*row)
        console.print(table)


@app.command()
def inspect(ctx: typer.Context, key: str, as_json: AsJson = None):
    """Show the last saved analysis for owner/repo#number."""
    with session(ctx) as conn:
        show(storage.get(conn, *split_key(key)), as_json)


@app.command()
def analyze(ctx: typer.Context, key: str, as_json: AsJson = None):
    """Refresh one issue: is it free, what do the rules say, and what to read."""
    with session(ctx) as conn, connect() as api:
        issue = refresh(api, conn, key, ctx.obj.login)
        show(issue, as_json)
        if issue.rules.files_error:
            raise typer.Exit(1)


def refresh_with_rules(api, conn, key, login):
    """A review needs the project's rules, so a failed read stops it here."""
    issue = refresh(api, conn, key, login)
    if issue.rules.files_error:
        raise DiscoveryError(unread_rules(issue.rules))
    return issue


@app.command()
def review_template(
    ctx: typer.Context,
    key: str,
    out: Annotated[Path | None, typer.Option(help="Create a new, unapproved review form.")] = None,
):
    """Refresh an issue and create a local review form. It does not record approval."""
    with session(ctx) as conn:
        preflight_output(out)
        with connect() as api:
            template = make_review_template(refresh_with_rules(api, conn, key, ctx.obj.login))
            output(json.dumps(template, indent=2), out)


def read_review_file(path):
    nonblocking = getattr(os, "O_NONBLOCK", 0)
    try:
        # Platforms without nonblocking opens still reject visibly nonregular files.
        if not nonblocking and not path.is_file():
            raise DiscoveryError("Review input must be a readable local file.")
        fd = os.open(path, os.O_RDONLY | nonblocking | getattr(os, "O_BINARY", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise DiscoveryError("Review input must be a readable local file.")
            with os.fdopen(fd, "rb", closefd=False) as file:
                raw = file.read(MAX_REVIEW_BYTES + 1)
        finally:
            os.close(fd)
    except OSError:
        raise DiscoveryError("Could not read the local review file.") from None
    if len(raw) > MAX_REVIEW_BYTES:
        raise DiscoveryError(f"Review file exceeds {MAX_REVIEW_BYTES} bytes.")
    return raw


@app.command()
def prepare(
    ctx: typer.Context,
    key: str,
    review_file: Annotated[Path | None, typer.Option(help="Completed local review JSON.")] = None,
    policy_reviewed: Annotated[bool, typer.Option("--policy-reviewed", hidden=True)] = False,
    policy_revision: Annotated[str | None, typer.Option(hidden=True)] = None,
    availability_reviewed: Annotated[
        bool, typer.Option("--availability-reviewed", hidden=True)
    ] = False,
    availability_revision: Annotated[str | None, typer.Option(hidden=True)] = None,
    out: Annotated[Path | None, typer.Option(help="Create a new UTF-8 JSON file.")] = None,
):
    """Refresh evidence and create a local handoff only from a completed review file."""
    if review_file is None or any(
        (
            policy_reviewed,
            policy_revision is not None,
            availability_reviewed,
            availability_revision is not None,
        )
    ):
        typer.echo(
            "Error: A completed --review-file is required; legacy review flags are not accepted. "
            "Run `oss review-template KEY --out review.json`, complete it, then use "
            "`oss prepare KEY --review-file review.json` without the old flags.",
            err=True,
        )
        raise typer.Exit(1)
    try:
        raw = read_review_file(review_file)
        parse_review(raw)
    except DiscoveryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from None
    with session(ctx) as conn:
        preflight_output(out)
        with connect() as api:
            issue = refresh_with_rules(api, conn, key, ctx.obj.login)
            packet = prepare_reviewed(issue, raw)
            output(json.dumps(packet, indent=2), out)


@app.command()
def status(ctx: typer.Context):
    """Show the cache size and latest successful observation."""
    with session(ctx) as conn:
        count, repos, checked = conn.execute(
            "SELECT count(*), count(distinct repo), max(checked) FROM issues"
        ).fetchone()
        typer.echo(
            f"{count} issues in {repos} repositories. Last observation: {checked or 'none'}."
        )


@app.command()
def export(
    ctx: typer.Context,
    format: Format = Format.json,
    out: Annotated[Path | None, typer.Option(help="Create a new report file.")] = None,
):
    """Export the cached ranking as JSON or Markdown."""
    with session(ctx) as conn:
        preflight_output(out)
        records = storage.ranked(conn, include_inactive=True)
        if format == Format.json:
            value = json.dumps([report(i) for i in records], indent=2)
        else:
            lines = [
                "# Discovery results",
                "",
                "| Issue | Title | Score | Availability | AI policy | External PRs |",
                "| --- | --- | ---: | --- | --- | --- |",
            ]
            now = datetime.now(UTC)
            for i in records:
                title = re.sub(r"([^\w\s])", r"\\\1", safe_text(i.title))
                url = f"https://github.com/{i.repo}/issues/{i.number}"
                availability = (
                    f"{i.availability} (stale)" if storage.is_stale(i, now) else i.availability
                )
                lines.append(
                    f"| [{i.key}]({url}) | {title} | {i.scores.total} | {availability} | "
                    f"{i.rules.ai} | {i.rules.participation_signal} |"
                )
            value = "\n".join(lines)
        output(value, out)
