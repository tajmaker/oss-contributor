import base64
import hashlib
import json
from contextlib import contextmanager
from itertools import count

import httpx
import pytest
from typer.testing import CliRunner

from oss_contributor import cli
from oss_contributor.analysis import Issue
from oss_contributor.github import DEFAULT_REQUEST_BUDGET, GitHub
from oss_contributor.review import review_template

ROOT = "/repos/example/project"
KEY = "example/project#7"
DATE = "2026-11-12T09:00:00Z"


class FixtureAPI:
    def __init__(self):
        self.raw = {
            "id": 7007,
            "number": 7,
            "state": "open",
            "title": "Example | problem",
            "updated_at": DATE,
            "assignees": [],
            "labels": [{"name": "good first issue"}],
            "reactions": {"+1": 4},
            "comments": 0,
            "body": "Steps to reproduce\n\x60\x60\x60js\nexample()\n\x60\x60\x60",
        }
        self.metadata = {
            "visibility": "public",
            "private": False,
            "language": "Python",
            "default_branch": "main",
            "license": {"spdx_id": "MIT"},
        }
        self.files = {"AGENTS.md": "Run the tests.", ".github/CONTRIBUTING.md": "Welcome."}
        self.events = []
        self.pulls = {}
        self.requests = []
        self.timeline_error = False
        self.issue_status = 200
        self.tree_truncated = False
        self.extra_routes = {}

    def respond(self, request):
        self.requests.append(request)
        assert request.method == "GET"
        assert request.url.host == "api.github.com"
        route = request.url.path.removeprefix(ROOT)
        blobs = {hashlib.sha256(name.encode()).hexdigest()[:40]: name for name in self.files}
        if request.url.path in self.extra_routes:
            return self.extra_routes[request.url.path]
        if route == "":
            data = self.metadata
        elif route == "/issues":
            assert request.url.params["state"] == "open"
            data = [{**self.raw, "number": 5, "pull_request": {}}]
            if self.raw["state"] == "open" and self.issue_status == 200:
                data.append(self.raw)
        elif route == "/git/trees/main":
            assert request.url.params["recursive"] == "1"
            data = {
                "truncated": self.tree_truncated,
                "tree": [{"type": "tree", "path": "tests"}]
                + [
                    {
                        "type": "blob",
                        "mode": "100644",
                        "sha": sha,
                        "path": name,
                        "size": len(self.files[name].encode()),
                    }
                    for sha, name in blobs.items()
                ],
            }
        elif route.startswith("/git/blobs/"):
            name = blobs[route.rsplit("/", 1)[-1]]
            data = {
                "encoding": "base64",
                "content": base64.b64encode(self.files[name].encode()).decode(),
            }
        elif route == "/issues/7":
            if self.issue_status != 200:
                return httpx.Response(self.issue_status)
            data = self.raw
        elif route.startswith("/pulls/"):
            data = self.pulls[int(route.rsplit("/", 1)[1])]
        elif route.endswith("/timeline"):
            if self.timeline_error:
                return httpx.Response(403)
            data = self.events
        else:
            raise AssertionError(f"Unexpected route: {route}")
        return httpx.Response(200, json=data)


@pytest.fixture
def upstream(monkeypatch):
    server = FixtureAPI()

    @contextmanager
    def connect(request_budget=DEFAULT_REQUEST_BUDGET):
        with httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(server.respond)
        ) as client:
            yield GitHub(client, request_budget=request_budget)

    monkeypatch.setattr(cli, "connect", connect)
    return server


@pytest.fixture
def run(tmp_path):
    def invoke(*args, ok=True):
        result = CliRunner().invoke(cli.app, ["--db", str(tmp_path / "cache.db"), *args])
        assert result.exit_code == (0 if ok else 1), (result.output, result.exception)
        return result.output

    return invoke


@pytest.fixture
def reviewed_file(tmp_path):
    sequence = count()

    def write(record, **changes):
        review = review_template(Issue.model_validate(record))
        review.update(
            intent="local_patch_plan",
            participation={
                "basis": "no_restriction_found",
                "sources": ["manual"],
                "reason": "I checked participation and the scope of the issue.",
            },
            ai_use={
                "scope": "analysis_only",
                "basis": "explicitly_allowed",
                "sources": ["manual"],
                "reason": "I checked the project's rules for this limited assistance.",
            },
            manual_source_note="I checked the upstream contribution rules and discussion manually.",
            discussion_note="I checked the reported claims and linked work.",
            problem="A valid input gives no result.",
            design="Use the existing validation path.",
            regression_test="Compare the valid input against the expected result.",
        )
        review.update(changes)
        path = tmp_path / f"review-{next(sequence)}.json"
        path.write_text(json.dumps(review), encoding="utf-8")
        return "--review-file", str(path)

    return write
