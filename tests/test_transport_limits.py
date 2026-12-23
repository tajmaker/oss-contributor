import sys
import traceback

import httpx
import pytest

from oss_contributor.github import DiscoveryError, GitHub, GitHubStatus, ScanLimit, connect

PATH = "/repos/test/project"


class ObservedStream(httpx.SyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.reads = 0
        self.closed = False

    def __iter__(self):
        for chunk in self.chunks:
            self.reads += 1
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk

    def close(self):
        self.closed = True


def transport(handler, **kwargs):
    return httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler), **kwargs
    )


@pytest.mark.parametrize("length", [None, "4"])
def test_body_cap_closes_stream_without_draining(monkeypatch, length):
    monkeypatch.setattr("oss_contributor.github.MAX_RESPONSE_BYTES", 5)
    body = ObservedStream(b"1234", b"56", b"do not read")
    headers = {} if length is None else {"Content-Length": length}
    with transport(lambda _: httpx.Response(200, headers=headers, stream=body)) as client:
        github = GitHub(client)
        with pytest.raises(DiscoveryError, match="exceeds 5 bytes"):
            github.get(PATH)
        assert github.requests_left == 199
    assert body.reads == 2
    assert body.closed


def test_oversize_content_length_fails_before_first_read(monkeypatch):
    monkeypatch.setattr("oss_contributor.github.MAX_RESPONSE_BYTES", 5)
    body = ObservedStream(b"never read")
    with transport(
        lambda _: httpx.Response(200, headers={"Content-Length": "6"}, stream=body)
    ) as client:
        with pytest.raises(DiscoveryError, match="exceeds 5 bytes"):
            GitHub(client).get(PATH)
    assert body.reads == 0
    assert body.closed


def test_exact_limit_keeps_response_json_links_and_request(monkeypatch):
    monkeypatch.setattr("oss_contributor.github.MAX_RESPONSE_BYTES", 7)
    body = ObservedStream(b'{"a"', b":1}")

    def handle(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"Link": f'<{PATH}?page=2>; rel="next"'}, stream=body)

    with transport(handle) as client:
        response = GitHub(client).get(PATH)
    assert response.json() == {"a": 1}
    assert response.links["next"]["url"] == f"{PATH}?page=2"
    assert response.request.url.host == "api.github.com"
    assert body.closed


def test_unexpected_encoding_is_rejected_without_decoding():
    body = ObservedStream(b"not even gzip")
    with transport(
        lambda _: httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=body)
    ) as client:
        with pytest.raises(DiscoveryError, match="Unexpected GitHub response encoding"):
            GitHub(client).get(PATH)
    assert body.reads == 0
    assert body.closed


def test_redirect_and_error_body_are_not_read_or_followed():
    body = ObservedStream(b"never read")

    def handle(request):
        assert request.url.host == "api.github.com"
        return httpx.Response(302, headers={"Location": "https://elsewhere.invalid/"}, stream=body)

    with transport(handle, follow_redirects=True) as client:
        with pytest.raises(GitHubStatus, match="HTTP 302"):
            GitHub(client).get(PATH)
    assert body.reads == 0
    assert body.closed


def test_streamed_forbidden_body_can_signal_secondary_rate_limit():
    body = ObservedStream(b'{"message":"secondary rate limit"}')
    with transport(lambda _: httpx.Response(403, stream=body)) as client:
        with pytest.raises(ScanLimit, match="60s"):
            GitHub(client).get(PATH)
    assert body.closed


def test_read_timeout_retries_after_stream_has_closed(monkeypatch):
    first = ObservedStream(b"partial", httpx.ReadTimeout("temporary"))
    responses = iter([httpx.Response(200, stream=first), httpx.Response(200, json={"ok": True})])

    def sleep(delay):
        assert first.closed
        assert delay == 1

    monkeypatch.setattr("oss_contributor.github.time.sleep", sleep)
    with transport(lambda _: next(responses)) as client:
        github = GitHub(client)
        assert github.get(PATH).json() == {"ok": True}
        assert github.requests_left == 198


def test_final_transport_error_does_not_print_raw_error(monkeypatch):
    def handle(_):
        raise httpx.ConnectError("sensitive transport details")

    monkeypatch.setattr("oss_contributor.github.time.sleep", lambda _: None)
    with transport(handle) as client:
        with pytest.raises(DiscoveryError, match="Network failure") as error:
            GitHub(client).get(PATH)
    assert "sensitive transport details" not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize(
    "scheme, message",
    [("socks5", r"install oss-contributor\[socks\]"), ("invalid", "proxy or TLS")],
)
def test_proxy_startup_diagnostic_hides_credentials(monkeypatch, scheme, message):
    for name in ("https_proxy", "http_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("HTTPS_PROXY", f"{scheme}://user:synthetic-password@proxy.invalid:1080")
    monkeypatch.setitem(sys.modules, "socksio", None)
    with pytest.raises(DiscoveryError, match=message) as error, connect():
        pytest.fail("must not start without the required proxy configuration")
    assert "synthetic-password" not in "".join(traceback.format_exception(error.value))


def test_repo_metadata_must_be_json_object():
    with transport(lambda _: httpx.Response(200, json=[])) as client:
        with pytest.raises(DiscoveryError, match=f"Unexpected response for {PATH}"):
            GitHub(client).public_repo("test/project")


def test_pagination_rejects_non_object_records_before_yielding():
    with transport(lambda _: httpx.Response(200, json=[{"id": 1}, "not a record"])) as client:
        with pytest.raises(DiscoveryError, match="Unexpected response"):
            next(GitHub(client).pages(f"{PATH}/issues"))
