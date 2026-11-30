import httpx
import pytest

from oss_contributor.github import DiscoveryError, GitHub, ScanLimit


def api(handler, **settings):
    return GitHub(
        httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler)),
        **settings,
    )


def test_pagination_rebuilds_same_origin_and_preserves_filters():
    seen = []

    def respond(request):
        seen.append(request)
        page = int(request.url.params["page"])
        headers = {"Link": '<https://other.invalid/next>; rel="next"'} if page == 1 else {}
        return httpx.Response(200, json=[{"page": page}], headers=headers)

    github = api(respond)
    assert list(github.pages("/repos/test/project/issues", labels="bug")) == [
        {"page": 1},
        {"page": 2},
    ]
    assert all(r.url.host == "api.github.com" and r.url.params["labels"] == "bug" for r in seen)


@pytest.mark.parametrize("kind", ["timeout", "unavailable", "short-limit"])
def test_transient_failure_retried(monkeypatch, kind):
    attempts = []
    delays = []

    def respond(request):
        attempts.append(request)
        if len(attempts) == 1:
            if kind == "timeout":
                raise httpx.ReadTimeout("temporary", request=request)
            if kind == "unavailable":
                return httpx.Response(503)
            return httpx.Response(429, headers={"retry-after": "2"})
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr("oss_contributor.github.time.sleep", delays.append)
    assert api(respond).get("/repos/test/project").json()["ok"]
    assert len(attempts) == 2
    assert delays == ([2] if kind == "short-limit" else [1])


@pytest.mark.parametrize(
    "code,headers,message",
    [
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "200"}, "100s"),
        (429, {"retry-after": "120"}, "120s"),
        (401, {}, "401"),
        (404, {}, "404"),
        (403, {}, "403"),
        (301, {"location": "https://elsewhere.invalid/"}, "301"),
    ],
)
def test_non_retryable_or_long_wait_fails_promptly(monkeypatch, code, headers, message):
    monkeypatch.setattr("oss_contributor.github.time.time", lambda: 100)
    monkeypatch.setattr(
        "oss_contributor.github.time.sleep", lambda _: pytest.fail("unexpected sleep")
    )
    with pytest.raises(DiscoveryError, match=message):
        api(lambda _: httpx.Response(code, headers=headers)).get("/repos/test/project")


def test_persistent_network_failure_stops_after_three_attempts(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        raise httpx.ConnectError("synthetic", request=request)

    monkeypatch.setattr("oss_contributor.github.time.sleep", lambda _: None)
    with pytest.raises(DiscoveryError, match="Network failure"):
        api(respond).get("/repos/test/project")
    assert len(calls) == 3


def test_pagination_stops_at_page_cap():
    seen = []

    def respond(request):
        seen.append(request.url.params["page"])
        return httpx.Response(
            200, json=[{"id": 1}], headers={"Link": '<https://api.github.com/next>; rel="next"'}
        )

    with pytest.raises(DiscoveryError, match="pagination limit"):
        list(api(respond, max_pages=2).pages("/repos/test/project/issues"))
    assert seen == ["1", "2"]


def test_retry_counts_towards_shared_request_budget(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(503)

    monkeypatch.setattr("oss_contributor.github.time.sleep", lambda _: None)
    github = api(respond, request_budget=2)
    with pytest.raises(ScanLimit, match="budget exhausted"):
        github.get("/repos/test/project/issues")
    with pytest.raises(ScanLimit):
        github.get("/repos/example/next/issues")
    assert len(calls) == 2
