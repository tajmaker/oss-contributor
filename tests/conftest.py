import base64
from contextlib import contextmanager

import httpx
import pytest
from typer.testing import CliRunner

from oss_contributor import cli
from oss_contributor.github import GitHub

ROOT = "/repos/example/project"
KEY = "example/project#7"
DATE = "2026-11-12T09:00:00Z"


class FixtureAPI:
    def __init__(self):
        self.raw = {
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
            "license": {"spdx_id": "MIT"},
        }
        self.files = {"AGENTS.md": "Run the tests.", ".github/CONTRIBUTING.md": "Welcome."}
        self.events = []
        self.pulls = {}
        self.requests = []
        self.timeline_error = False

    def respond(self, request):
        self.requests.append(request)
        assert request.method == "GET"
        assert request.url.host == "api.github.com"
        route = request.url.path.removeprefix(ROOT)
        if route == "":
            data = self.metadata
        elif route == "/issues":
            data = [{**self.raw, "number": 5, "pull_request": {}}, self.raw]
        elif route == "/contents":
            data = [{"type": "dir", "name": name} for name in (".github", "tests")]
            data += [{"type": "file", "name": k} for k in self.files if "/" not in k]
        elif route == "/contents/.github":
            data = [{"type": "file", "name": k.split("/")[1]} for k in self.files if "/" in k]
        elif route.startswith("/contents/"):
            data = {
                "encoding": "base64",
                "content": base64.b64encode(
                    self.files[route.removeprefix("/contents/")].encode()
                ).decode(),
            }
        elif route == "/issues/7":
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
    def connect():
        with httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(server.respond)
        ) as client:
            yield GitHub(client)

    monkeypatch.setattr(cli, "connect", connect)
    return server


@pytest.fixture
def run(tmp_path):
    def invoke(*args, ok=True):
        result = CliRunner().invoke(cli.app, ["--db", str(tmp_path / "cache.db"), *args])
        assert result.exit_code == (0 if ok else 1), (result.output, result.exception)
        return result.output

    return invoke
