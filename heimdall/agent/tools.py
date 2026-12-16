from contextlib import closing
from ipaddress import IPv6Address, ip_address
import socket

import httpx
import feedparser
import trafilatura
from urllib.parse import urlparse

from langchain_core.tools import tool

from datetime import datetime, timedelta, timezone

from heimdall.config.topics import DAILY_TOPICS, TopicConfig
from heimdall.schemas.schemas import FeedItem, FetchedArticle

MAX_ARTICLE_CHARS = 12_000
MAX_ARTICLE_BODY_BYTES = 2 * 1024 * 1024
MAX_ITEMS_PER_FEED = 3
MAX_ITEMS_PER_TOPIC = 15
MAX_FETCHES_PER_TOPIC = 10
MAX_ARTICLE_REDIRECTS = 3


def topic_helper(topic_name: str) -> TopicConfig:
    """Return the configured topic matching ``topic_name`` case-insensitively."""
    normalized_topic_name = topic_name.strip().casefold()

    for configured_topic in DAILY_TOPICS:
        if configured_topic.name.casefold() == normalized_topic_name:
            return configured_topic

    valid_topics = ", ".join(t.name for t in DAILY_TOPICS)
    raise ValueError(
        f"{topic_name!r} is not a configured topic. Valid topics: {valid_topics}"
    )

def source_from_url(url: str) -> str:
    """Return the domain/source name from an article URL."""
    return urlparse(url).netloc.lower().removeprefix("www.")


class _UnsafeArticleDestination(httpx.RequestError):
    """An article URL points outside the allowed public network."""


class _ArticleTooLarge(Exception):
    """The HTML body exceeded the download limit."""


class _UnsupportedArticleEncoding(Exception):
    """The response used compression despite requesting uncompressed HTML."""


def _public_addresses(url: httpx.URL) -> list[str]:
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise _UnsafeArticleDestination("Expected an HTTP(S) URL without credentials")

    port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise _UnsafeArticleDestination("Invalid article port")

    try:
        records = socket.getaddrinfo(
            url.raw_host.decode("ascii"), port, type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise httpx.ConnectError("Could not resolve article hostname") from exc

    addresses: list[str] = []
    for _, _, _, _, sockaddr in records:
        address = ip_address(sockaddr[0])
        if isinstance(address, IPv6Address):
            if (
                address.scope_id is not None
                or address.is_site_local
                or address.sixtofour is not None
                or address.teredo is not None
            ):
                raise _UnsafeArticleDestination("Article hostname resolves to an unsupported IPv6 address")
            if address.ipv4_mapped is not None:
                address = address.ipv4_mapped
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise _UnsafeArticleDestination("Article hostname resolves to a non-public address")
        addresses.append(str(address))

    return list(dict.fromkeys(addresses))


class _PublicArticleTransport(httpx.HTTPTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        connection_error: httpx.RequestError = httpx.ConnectError("No article addresses found")
        for address in _public_addresses(request.url):
            # Keep the HTTP Host header and TLS identity while dialing the checked IP.
            pinned_request = httpx.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers,
                stream=request.stream,
                extensions={
                    **request.extensions,
                    "sni_hostname": request.url.raw_host.decode("ascii"),
                },
            )
            try:
                return super().handle_request(pinned_request)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                connection_error = exc
        raise connection_error


def _read_article_html(response: httpx.Response) -> str:
    content_encoding = response.headers.get("content-encoding", "identity")
    if content_encoding.strip().lower() != "identity":
        raise _UnsupportedArticleEncoding("Expected uncompressed HTML")

    body = bytearray()
    for chunk in response.iter_raw(chunk_size=64 * 1024):
        if len(body) + len(chunk) > MAX_ARTICLE_BODY_BYTES:
            raise _ArticleTooLarge("Article exceeds the 2 MiB limit")
        body.extend(chunk)

    try:
        return body.decode(response.encoding or "utf-8", errors="replace")
    except (LookupError, UnicodeError):
        return body.decode("utf-8", errors="replace")


def _get_article_response(url: str) -> tuple[httpx.Response, str | None]:
    # Avoid reusing a connection when two hostnames resolve to the same IP.
    transport = _PublicArticleTransport(
        trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)
    )
    with httpx.Client(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        timeout=15,
        headers={"User-Agent": "Heimdall/0.1", "Accept-Encoding": "identity"},
    ) as client:
        request = client.build_request("GET", url)
        for _ in range(MAX_ARTICLE_REDIRECTS + 1):
            with closing(client.send(request, stream=True)) as response:
                if response.next_request is None:
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "").lower()
                    if "html" not in content_type:
                        return response, None
                    return response, _read_article_html(response)
                request = response.next_request

        raise httpx.TooManyRedirects("Article redirect limit exceeded", request=request)


def _search_rss(topic_name: str) -> list[dict]:
    """Search the configured RSS sources for recent articles related to the topic."""

    topic = topic_helper(topic_name)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=topic.freshness_days)

    all_items: list[FeedItem] = []

    for feed_url in topic.rss_sources:
        try:
            response = httpx.get(
                feed_url,
                timeout=10,
                follow_redirects=True,
                headers={"User-Agent": "Heimdall/0.1"},
            )
            response.raise_for_status()
        except httpx.HTTPError:
            continue

        feed = feedparser.parse(response.text)

        feed_items: list[FeedItem] = []

        for entry in feed.entries:
            title = entry.get("title")
            url = entry.get("link")
            snippet = entry.get("summary") or entry.get("description") or None
            publisher = entry.get("publisher") or feed.feed.get("title")
            published_parts = entry.get("published_parsed") or entry.get("updated_parsed")

            if not title or not url or not publisher or not published_parts:
                continue

            try:
                published_at = datetime(
                    *published_parts[:6],
                    tzinfo=timezone.utc,
                )
                if not cutoff <= published_at <= now:
                    continue

                feed_item = FeedItem(
                    title=title,
                    url=url,
                    source=source_from_url(url),
                    snippet=snippet,
                    publisher=publisher,
                    published_at=published_at,
                )
            except ValueError as exc:
                print(f"[warn] Skipping malformed RSS entry in {feed_url}: {exc}")
                continue

            feed_items.append(feed_item)

        # Cap per feed (newest first) so one busy feed can't crowd out the others.
        feed_items.sort(key=lambda item: item.published_at, reverse=True)
        all_items.extend(feed_items[:MAX_ITEMS_PER_FEED])

    all_items.sort(key=lambda item: item.published_at, reverse=True)
    return [item.model_dump(mode="json") for item in all_items[:MAX_ITEMS_PER_TOPIC]]


def _article_tool_result(fetched: FetchedArticle) -> dict:
    return {
        "url": str(fetched.final_url),
        "ok": True,
        "source": fetched.source,
        "article": fetched.article[:MAX_ARTICLE_CHARS],
        "truncated": len(fetched.article) > MAX_ARTICLE_CHARS,
    }


def build_fetch_article_tool(
    article_cache: dict[str, FetchedArticle],
    allowed_urls: set[str],
):
    fetch_count = 0

    @tool(description="Fetch article text from a URL.")
    def fetch_article(url: str) -> dict:
        """Fetch one article URL and return extracted article text."""
        nonlocal fetch_count

        if url not in allowed_urls:
            return {"ok": False, "error": "url_not_discovered"}

        cached = article_cache.get(url)
        if cached is not None:
            return _article_tool_result(cached)

        if fetch_count >= MAX_FETCHES_PER_TOPIC: 
            return {
                "ok": False, 
                "error": "Fetch has been called the max number of times", 
            }
        fetch_count += 1

        try:
            response, html = _get_article_response(url)
        except (_UnsafeArticleDestination, httpx.InvalidURL):
            return {"url": url, "ok": False, "error": "unsafe_destination"}
        except _ArticleTooLarge:
            return {"url": url, "ok": False, "error": "article_too_large"}
        except _UnsupportedArticleEncoding:
            return {"url": url, "ok": False, "error": "unsupported_content_encoding"}
        except httpx.HTTPStatusError as exc:
            return {
                "url": url,
                "ok": False,
                "error": "bad_status",
                "status_code": exc.response.status_code,
            }
        except httpx.RequestError as exc:
            return {
                "url": url,
                "ok": False,
                "error": "request_failed",
                "message": str(exc),
            }

        final_url = str(response.url)

        if html is None:
            content_type = response.headers.get("content-type", "").lower()
            return {
                "url": final_url,
                "ok": False,
                "error": "unsupported_content_type",
                "content_type": content_type or "missing",
                "status_code": response.status_code,
            }

        article = trafilatura.extract(html, url=final_url) or ""

        if not article:
            return {
                "url": final_url,
                "ok": False,
                "error": "no_article_text_found",
                "status_code": response.status_code,
            }

        cached_article = FetchedArticle(
            final_url=final_url, 
            source=source_from_url(final_url), 
            article=article, 
            truncated=False
        )

        article_cache[url] = cached_article

        return {**_article_tool_result(cached_article), "status_code": response.status_code}
    return fetch_article

def build_tools(article_cache: dict[str, FetchedArticle]):
    allowed_urls: set[str] = set()

    @tool
    def search_rss(topic_name: str) -> list[dict]:
        """Search the configured RSS feeds for recent articles."""
        items = _search_rss(topic_name)
        allowed_urls.update(item["url"] for item in items)
        return items

    return [search_rss, build_fetch_article_tool(article_cache, allowed_urls)]
