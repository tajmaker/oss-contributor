"""Bounded, read-only access to GitHub's public repository data."""

import math
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime

import httpx

REPO = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}"
DEFAULT_REQUEST_BUDGET = 200
MAX_PAGES = 10
# A page can contain up to 100 issue or timeline records; cap the buffered JSON.
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class DiscoveryError(Exception):
    """A concise user-facing failure."""


class ScanLimit(DiscoveryError):
    """The shared request budget or GitHub rate limit prevents further requests."""


class GitHubStatus(DiscoveryError):
    def __init__(self, status, path):
        self.status = status
        super().__init__(f"GitHub returned HTTP {status} for {path}.")


class NetworkFailure(DiscoveryError):
    """No answer from GitHub after all attempts."""


def failure_reason(exc):
    """A few words on why a document is missing, for a record that is otherwise kept."""
    if isinstance(exc, GitHubStatus):
        return f"HTTP {exc.status}"
    if isinstance(exc, NetworkFailure):
        return "network failure"
    return "unexpected response"


def repository(value: str) -> str:
    if not re.fullmatch(REPO, value) or value.split("/")[-1] in {".", ".."}:
        raise DiscoveryError("Expected a GitHub repository in owner/name form.")
    return value.lower()


@contextmanager
def connect(request_budget=DEFAULT_REQUEST_BUDGET):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token := os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        client = httpx.Client(
            base_url="https://api.github.com", headers=headers, timeout=20, follow_redirects=False
        )
    except ImportError:
        raise DiscoveryError(
            "GitHub HTTP client dependency missing. For SOCKS proxies, install "
            "oss-contributor[socks]."
        ) from None
    except (OSError, ValueError, httpx.InvalidURL):
        raise DiscoveryError(
            "Invalid GitHub HTTP client proxy or TLS certificate settings."
        ) from None
    with client:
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


def read_response(response, path):
    # The request asks for identity encoding. Reject other encodings before
    # iteration so a small compressed chunk cannot inflate past the limit.
    if response.headers.get("Content-Encoding", "identity").strip().lower() != "identity":
        raise DiscoveryError(f"Unexpected GitHub response encoding for {path}.")
    limit_error = f"GitHub response exceeds {MAX_RESPONSE_BYTES} bytes for {path}."
    length = response.headers.get("Content-Length", "").strip().lstrip("0")
    if length.isascii() and length.isdecimal():
        if len(length) > len(str(MAX_RESPONSE_BYTES)) or int(length) > MAX_RESPONSE_BYTES:
            raise DiscoveryError(limit_error)
    body = bytearray()
    for chunk in response.iter_bytes():
        if len(chunk) > MAX_RESPONSE_BYTES - len(body):
            raise DiscoveryError(limit_error)
        body.extend(chunk)
    return httpx.Response(
        response.status_code,
        headers=response.headers,
        content=bytes(body),
        request=response.request,
    )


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
                with self.client.stream(
                    "GET",
                    path,
                    params=params,
                    headers={"Accept-Encoding": "identity"},
                    follow_redirects=False,
                ) as response:
                    status = response.status_code
                    if status == 200:
                        return read_response(response, path)
                    limited = status == 429 or (
                        status == 403
                        and (
                            "retry-after" in response.headers
                            or response.headers.get("x-ratelimit-remaining") == "0"
                            or "rate limit" in read_response(response, path).text.lower()
                        )
                    )
                    delay = (
                        retry_delay(response, attempt)
                        if limited or status in {500, 502, 503, 504}
                        else None
                    )
            except httpx.TransportError:
                if attempt == 2:
                    raise NetworkFailure(f"Network failure while reading {path}.") from None
                time.sleep(2**attempt)
                continue
            if delay is not None:
                if delay <= 10 and attempt < 2:
                    time.sleep(delay)
                    continue
                if limited:
                    raise ScanLimit(f"GitHub rate limit on {path}. Retry in {delay}s or later.")
            raise GitHubStatus(status, path)

    def pages(self, path, **params) -> Iterator[dict]:
        for page in range(1, self.max_pages + 1):
            response = self.get(path, params={**params, "per_page": 100, "page": page})
            items = response.json()
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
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
        repo = repository(repo)
        path = f"/repos/{repo}"
        data = self.get(path).json()
        if not isinstance(data, dict):
            raise DiscoveryError(f"Unexpected response for {path}.")
        if data.get("visibility") != "public" or data.get("private") is not False:
            raise DiscoveryError(f"Only public repositories are supported: {repo}.")
        full_name = data.get("full_name", repo)
        branch = data.get("default_branch")
        language = data.get("language")
        license_data = data.get("license")
        if (
            not isinstance(full_name, str)
            or full_name.lower() != repo
            or not isinstance(branch, str)
            or not branch.strip()
            or (language is not None and not isinstance(language, str))
            or (license_data is not None and not isinstance(license_data, dict))
        ):
            raise DiscoveryError(f"Invalid GitHub repository metadata for {repo}.")
        spdx = (license_data or {}).get("spdx_id")
        if spdx is not None and not isinstance(spdx, str):
            raise DiscoveryError(f"Invalid GitHub repository metadata for {repo}.")
        return data
