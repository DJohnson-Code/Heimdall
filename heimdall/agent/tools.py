import httpx
import feedparser
import trafilatura
from urllib.parse import urlparse

from langchain_core.tools import tool

from datetime import datetime, timedelta, timezone

from heimdall.config.topics import DAILY_TOPICS, TopicConfig
from heimdall.schemas.schemas import FeedItem, FetchedArticle

MAX_ARTICLE_CHARS = 12_000
MAX_ITEMS_PER_FEED = 3
MAX_ITEMS_PER_TOPIC = 15
MAX_FETCHES_PER_TOPIC = 10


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


@tool(description="Searches rss feeds for articles related to the topic_name.")
def search_rss(topic_name: str) -> list[dict]:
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

def build_fetch_article_tool(article_cache: dict[str, FetchedArticle]):
    fetch_count = 0

    @tool(description="Fetch article text from a URL.")
    def fetch_article(url: str) -> dict:
        """Fetch one article URL and return extracted article text."""
        nonlocal fetch_count

        if fetch_count >= MAX_FETCHES_PER_TOPIC: 
            return {
                "ok": False, 
                "error": "Fetch has been called the max number of times", 
            }
        fetch_count += 1

        try:
            response = httpx.get(
                url,
                timeout=15,
                follow_redirects=True,
                headers={"User-Agent": "Heimdall/0.1"},
            )
            response.raise_for_status()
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

        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type:
            return {
                "url": final_url,
                "ok": False,
                "error": "unsupported_content_type",
                "content_type": content_type or "missing",
                "status_code": response.status_code,
            }

        article = trafilatura.extract(response.text, url=final_url) or ""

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

        return {
            "url": final_url,
            "ok": True,
            "status_code": response.status_code,
            "source": source_from_url(final_url),
            "article": article[:MAX_ARTICLE_CHARS],
            "truncated": len(article) > MAX_ARTICLE_CHARS,
        }
    return fetch_article
    
def build_tools(article_cache: dict[str, FetchedArticle]): 
    return [search_rss, build_fetch_article_tool(article_cache)]
