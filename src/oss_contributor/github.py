"""Bounded, read-only access to GitHub's public repository data."""

import math
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime

import httpx

DEFAULT_REPOS = (
    "maplibre/maplibre-gl-js",
    "maplibre/maplibre-native",
    "ollama/ollama",
    "ggml-org/llama.cpp",
    "Project-OSRM/osrm-backend",
    "stadiaMaps/ferrostar",
)
REPO = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}"
DEFAULT_REQUEST_BUDGET = 200
MAX_PAGES = 10


class DiscoveryError(Exception):
    """A concise user-facing failure."""


class ScanLimit(DiscoveryError):
    """The shared request budget or GitHub rate limit prevents further requests."""


class GitHubStatus(DiscoveryError):
    def __init__(self, status, path):
        self.status = status
        super().__init__(f"GitHub returned HTTP {status} for {path}.")


def repository(value: str) -> str:
    if not re.fullmatch(REPO, value) or value.split("/")[-1] in {".", ".."}:
        raise DiscoveryError("Expected a GitHub repository in owner/name form.")
    return value.lower()


@contextmanager
def connect(request_budget=DEFAULT_REQUEST_BUDGET):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token := os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(
        base_url="https://api.github.com", headers=headers, timeout=20, follow_redirects=False
    ) as client:
        yield GitHub(client, request_budget=request_budget)


def retry_delay(response, attempt):
    delay = 2**attempt
    retry = response.headers.get("Retry-After")
    try:
        if retry:
            delay = (
                int(retry)
                if retry.isdigit()
                else parsedate_to_datetime(retry).timestamp() - time.time()
            )
        elif response.headers.get("X-RateLimit-Remaining") == "0":
            delay = int(response.headers["X-RateLimit-Reset"]) - time.time()
        elif response.status_code in {403, 429}:
            delay = 60
    except (ValueError, KeyError, TypeError, OverflowError):
        delay = 60
    return max(1, math.ceil(delay))


class GitHub:
    def __init__(self, client, *, request_budget=DEFAULT_REQUEST_BUDGET, max_pages=MAX_PAGES):
        self.client = client
        self.requests_left = request_budget
        self.max_pages = max_pages

    def get(self, path, *, params=None):
        if not path.startswith("/repos/") or ".." in path.split("/") or "\\" in path:
            raise DiscoveryError("Invalid GitHub API path.")
        for attempt in range(3):
            if not self.requests_left:
                raise ScanLimit("GitHub request budget exhausted.")
            self.requests_left -= 1
            try:
                response = self.client.get(path, params=params)
            except httpx.TransportError as exc:
                if attempt == 2:
                    raise DiscoveryError(f"Network failure while reading {path}.") from exc
                time.sleep(2**attempt)
                continue
            if response.status_code == 200:
                return response
            limited = response.status_code == 429 or (
                response.status_code == 403
                and (
                    "retry-after" in response.headers
                    or response.headers.get("x-ratelimit-remaining") == "0"
                    or "rate limit" in response.text.lower()
                )
            )
            if limited or response.status_code in {500, 502, 503, 504}:
                delay = retry_delay(response, attempt)
                if delay <= 10 and attempt < 2:
                    time.sleep(delay)
                    continue
                if limited:
                    raise ScanLimit(f"GitHub rate limit on {path}. Retry in {delay}s or later.")
            raise GitHubStatus(response.status_code, path)

    def pages(self, path, **params) -> Iterator[dict]:
        for page in range(1, self.max_pages + 1):
            response = self.get(path, params={**params, "per_page": 100, "page": page})
            items = response.json()
            if not isinstance(items, list):
                raise DiscoveryError(f"Unexpected response for {path}.")
            yield from items
            if "next" not in response.links:
                return
            # GitHub may return links using repository IDs. Rebuild on our trusted endpoint.
            if not items:
                raise DiscoveryError(f"Empty intermediate page for {path}.")
        raise DiscoveryError(
            f"GitHub pagination limit ({self.max_pages} pages) reached for {path}."
        )

    def public_repo(self, repo):
        data = self.get(f"/repos/{repository(repo)}").json()
        if data.get("visibility") != "public" or data.get("private") is not False:
            raise DiscoveryError(f"Only public repositories are supported: {repo}.")
        return data
