import socket
from collections.abc import Iterator
from unittest.mock import Mock

import httpx
import pytest

from heimdall.agent import tools
from heimdall.schemas.schemas import FetchedArticle

RSS_URL = "https://news.example/first"
FINAL_URL = "https://publisher.example/article"
PUBLIC_IP = "93.184.216.34"


class _Body(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.read_count = 0

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self.chunks:
            self.read_count += 1
            yield chunk


def _html_response(body: _Body) -> httpx.Response:
    return httpx.Response(200, headers={"Content-Type": "text/html"}, stream=body)


def _stub_http(
    monkeypatch: pytest.MonkeyPatch,
    responses: list[httpx.Response],
    resolved_hosts: dict[str, str] | None = None,
) -> tuple[list[httpx.Request], list[str]]:

    requests: list[httpx.Request] = []
    lookups: list[str] = []

    addresses = (
        {"news.example": PUBLIC_IP} if resolved_hosts is None else resolved_hosts
    )

    def resolve(host: str, port: int, *, type: int) -> list[tuple]:
        lookups.append(host)
        address = addresses[host]
        if ":" in address:
            return [(socket.AF_INET6, type, 0, "", (address, port, 0, 0))]
        return [(socket.AF_INET, type, 0, "", (address, port))]

    def send(_transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert len(requests) <= len(responses), f"Unexpected request: {request.url}"
        return responses[len(requests) - 1]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    # Keep Heimdall's transport checks active; replace only the actual HTTP I/O.
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    return requests, lookups


def test_unlisted_url_is_blocked_even_when_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = {
        RSS_URL: FetchedArticle(
            final_url=FINAL_URL,
            source="publisher.example",
            article="Text",
            truncated=False,
        )
    }
    requests, lookups = _stub_http(monkeypatch, [])
    fetch = tools.build_fetch_article_tool(cache, allowed_urls=set())

    assert fetch.invoke({"url": RSS_URL}) == {
        "ok": False,
        "error": "url_not_discovered",
    }
    assert requests == lookups == []


def test_public_redirect_preserves_host_and_uses_validated_ips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The configured environment proxy must not replace the validated direct transport.
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:8080")
    monkeypatch.setenv("NO_PROXY", "")
    redirect_body = _Body([b"Redirect body"])
    responses = [
        httpx.Response(302, headers={"Location": FINAL_URL}, stream=redirect_body),
        _html_response(_Body([b"<html>Article</html>"])),
    ]
    requests, lookups = _stub_http(
        monkeypatch,
        responses,
        {"news.example": PUBLIC_IP, "publisher.example": "1.1.1.1"},
    )
    monkeypatch.setattr(tools.trafilatura, "extract", Mock(return_value="Article text"))
    cache: dict[str, FetchedArticle] = {}
    fetch = tools.build_fetch_article_tool(cache, {RSS_URL})

    result = fetch.invoke({"url": RSS_URL})

    assert result["ok"] is True
    assert result["url"] == str(cache[RSS_URL].final_url) == FINAL_URL
    assert lookups == ["news.example", "publisher.example"]
    assert [request.url.host for request in requests] == [PUBLIC_IP, "1.1.1.1"]
    assert [request.headers["Host"] for request in requests] == lookups
    assert [request.extensions["sni_hostname"] for request in requests] == lookups
    assert responses[0].is_closed and redirect_body.read_count == 0


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "100.64.0.1", "fd00::1"])
def test_redirect_to_non_public_address_is_blocked_before_http(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    requests, lookups = _stub_http(
        monkeypatch,
        [httpx.Response(302, headers={"Location": FINAL_URL})],
        {"news.example": PUBLIC_IP, "publisher.example": address},
    )
    cache: dict[str, FetchedArticle] = {}
    fetch = tools.build_fetch_article_tool(cache, {RSS_URL})

    result = fetch.invoke({"url": RSS_URL})

    assert result["error"] == "unsafe_destination"
    assert lookups == ["news.example", "publisher.example"]
    assert [request.url.host for request in requests] == [PUBLIC_IP]
    assert not cache


@pytest.mark.parametrize("redirect_count", [3, 4], ids=["at-limit", "over-limit"])
def test_fetch_follows_at_most_three_redirects(
    monkeypatch: pytest.MonkeyPatch, redirect_count: int
) -> None:
    responses = [
        httpx.Response(302, headers={"Location": f"/hop-{hop}"})
        for hop in range(1, redirect_count + 1)
    ]
    responses.append(_html_response(_Body([b"<html>Article</html>"])))
    requests, _ = _stub_http(monkeypatch, responses)
    monkeypatch.setattr(tools.trafilatura, "extract", Mock(return_value="Article text"))
    fetch = tools.build_fetch_article_tool({}, {RSS_URL})

    result = fetch.invoke({"url": RSS_URL})

    assert [request.url.path for request in requests] == [
        "/first",
        "/hop-1",
        "/hop-2",
        "/hop-3",
    ]
    if redirect_count == 3:
        assert result["ok"] is True
        assert result["url"] == "https://news.example/hop-3"
    else:
        assert result["error"] == "request_failed"
        assert "redirect limit" in result["message"]


@pytest.mark.parametrize("extra", [b"", b"x"], ids=["at-limit", "one-byte-over"])
def test_fetch_caps_streamed_body_without_content_length(
    monkeypatch: pytest.MonkeyPatch, extra: bytes
) -> None:
    limit = 2 * 1024 * 1024
    chunks = [b"x" * (64 * 1024)] * 32
    body = _Body([*chunks, extra] if extra else chunks)
    response = _html_response(body)
    requests, _ = _stub_http(monkeypatch, [response])
    extract = Mock(return_value="Article text")
    monkeypatch.setattr(tools.trafilatura, "extract", extract)
    cache: dict[str, FetchedArticle] = {}
    fetch = tools.build_fetch_article_tool(cache, {RSS_URL})

    result = fetch.invoke({"url": RSS_URL})

    assert response.is_closed
    assert requests[0].headers["Accept-Encoding"] == "identity"
    if extra:
        assert result["error"] == "article_too_large"
        assert not cache
        extract.assert_not_called()
    else:
        assert result["ok"] is True
        assert cache[RSS_URL].article == "Article text"
        extract.assert_called_once()
        assert len(extract.call_args.args[0]) == limit


def test_cache_hit_skips_fetch_and_preserves_network_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second_url = "https://news.example/second"
    third_url = "https://news.example/third"
    requests, _ = _stub_http(
        monkeypatch,
        [_html_response(_Body([b"first"])), _html_response(_Body([b"second"]))],
    )
    monkeypatch.setattr(tools, "MAX_FETCHES_PER_TOPIC", 2)
    full_text = "x" * (tools.MAX_ARTICLE_CHARS + 1)
    extract = Mock(return_value=full_text)
    monkeypatch.setattr(tools.trafilatura, "extract", extract)
    cache: dict[str, FetchedArticle] = {}
    fetch = tools.build_fetch_article_tool(cache, {RSS_URL, second_url, third_url})

    fresh = fetch.invoke({"url": RSS_URL})
    cached = fetch.invoke({"url": RSS_URL})

    assert fresh == {**cached, "status_code": 200}
    assert cached["ok"] is True and cached["truncated"] is True
    assert len(cached["article"]) == tools.MAX_ARTICLE_CHARS
    assert cache[RSS_URL].article == full_text
    assert fetch.invoke({"url": second_url})["ok"] is True
    assert fetch.invoke({"url": RSS_URL}) == cached
    assert fetch.invoke({"url": third_url})["ok"] is False
    assert [request.url.path for request in requests] == ["/first", "/second"]
    assert extract.call_count == 2
