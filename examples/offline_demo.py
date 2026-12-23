"""Run the real CLI against an invented GitHub project, entirely offline."""

import base64
import json
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from typer.testing import CliRunner

from oss_contributor import cli
from oss_contributor.github import DEFAULT_REQUEST_BUDGET, GitHub

HOST = "https://api.github.com"
REPO = "example/demo-project"
ROOT = f"/repos/{REPO}"
DATE = "2026-01-01T00:00:00Z"
POLICY = b"AI-assisted contributions require human review and disclosure."
GUIDE = b"Read AI_POLICY.md and verify changes yourself before contributing."
DOCUMENTS = {"AI_POLICY.md": POLICY, "CONTRIBUTING.md": GUIDE}

ISSUES = {
    7: ("Correct the example preview", 0),
    8: ("Close the example status dialog", 1),
}
TIMELINES = {
    7: [
        {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "number": 12,
                    "repository_url": HOST + ROOT,
                    "state": "open",
                    "pull_request": {},
                }
            },
        }
    ],
    8: [
        {
            "event": "commented",
            "id": 108,
            "body": "I am working on this.",
            "created_at": DATE,
            "updated_at": DATE,
            "user": {"login": "fictional-dev", "type": "User"},
        }
    ],
}


def mock_github(request: httpx.Request) -> httpx.Response:
    """Every response is described locally; unexpected requests fail immediately."""
    if request.method != "GET" or request.url.host != "api.github.com":
        raise AssertionError(f"Unexpected request: {request.method} {request.url.host}")
    documents = {sha256(doc).hexdigest()[:40]: (name, doc) for name, doc in DOCUMENTS.items()}
    routes = {
        ROOT: {
            "full_name": REPO,
            "visibility": "public",
            "private": False,
            "default_branch": "main",
            "language": "Python",
            "license": {"spdx_id": "MIT"},
        },
        f"{ROOT}/git/trees/main": {
            "truncated": False,
            "tree": [
                {
                    "type": "blob",
                    "mode": "100644",
                    "sha": blob,
                    "path": name,
                    "size": len(doc),
                }
                for blob, (name, doc) in documents.items()
            ],
        },
    }
    for blob, (_, doc) in documents.items():
        routes[f"{ROOT}/git/blobs/{blob}"] = {
            "encoding": "base64",
            "content": base64.b64encode(doc).decode("ascii"),
        }
    for number, (title, comment_count) in ISSUES.items():
        routes[f"{ROOT}/issues/{number}"] = {
            "number": number,
            "title": title,
            "state": "open",
            "updated_at": DATE,
            "assignees": [],
            "labels": [{"name": "help wanted"}],
            "comments": comment_count,
            "body": "Steps to reproduce\nOpen the example page.",
        }
        routes[f"{ROOT}/issues/{number}/timeline"] = TIMELINES[number]

    try:
        payload = routes[request.url.path]
    except KeyError as exc:
        raise AssertionError(f"Unexpected mock route: {request.url.path}") from exc
    return httpx.Response(200, json=payload)


@contextmanager
def connect_mock(request_budget: int = DEFAULT_REQUEST_BUDGET):
    with httpx.Client(
        base_url=HOST,
        transport=httpx.MockTransport(mock_github),
        trust_env=False,
    ) as client:
        yield GitHub(client, request_budget=request_budget)


def main() -> None:
    runner = CliRunner()
    with (
        TemporaryDirectory(prefix="oss-demo-") as directory,
        patch.object(cli, "connect", connect_mock),
    ):
        db = str(Path(directory) / "demo.sqlite3")
        print("Synthetic fixture: no network, token, model, or persistent data.")
        print(f"Illustrative policy: {POLICY.decode('ascii')}")
        for number, status, reason in (
            (7, "occupied", "related open PR #12"),
            (8, "check discussion", "an unconfirmed claim in the discussion"),
        ):
            key = f"{REPO}#{number}"
            result = runner.invoke(cli.app, ["--db", db, "analyze", key])
            if result.exit_code != 0:
                raise RuntimeError(result.output) from result.exception
            record = json.loads(result.stdout)
            if record["availability"] != status:
                raise RuntimeError(f"Unexpected availability: {record['availability']}")

            # Simulate an operator confirming *only* the policy of this fictional project.
            # No real review or authorization is asserted, and no packet is written.
            packet = Path(directory) / f"{number}.json"
            prepared = runner.invoke(
                cli.app,
                [
                    "--db",
                    db,
                    "prepare",
                    key,
                    "--policy-reviewed",
                    "--policy-revision",
                    record["rules"]["revision"],
                    "--availability-revision",
                    record["availability_revision"],
                    "--out",
                    str(packet),
                ],
            )
            expected = "occupied" if number == 7 else "--availability-reviewed"
            if prepared.exit_code != 1 or expected not in prepared.output or packet.exists():
                raise RuntimeError("The expected handoff refusal did not happen.")
            print(f"{key}: {status} ({reason})")
            print(f"  Policy source: {', '.join(record['rules']['files'])}")
            print(f"  Handoff not created: {prepared.output.strip()}")


if __name__ == "__main__":
    main()
