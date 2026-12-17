from datetime import datetime, timezone

from heimdall.pipeline.article_builder import article_builder
from heimdall.schemas.schemas import ArticleCandidate, FetchedArticle


def _candidate(slug: str) -> ArticleCandidate:
    return ArticleCandidate(
        title=slug,
        url=f"https://news.example/{slug}",
        source="news.example",
        publisher="Example News",
        published_at=datetime(2026, 12, 16, tzinfo=timezone.utc),
        selection_reason="Relevant",
    )


def test_deduplicates_by_final_url_but_looks_up_original_rss_url() -> None:
    first = _candidate("first")
    alias = _candidate("alias")
    other = _candidate("other")
    shared = FetchedArticle(
        final_url="https://publisher.example/shared",
        source="publisher.example",
        article="Shared article",
        truncated=False,
    )
    distinct = FetchedArticle(
        final_url="https://publisher.example/other",
        source="publisher.example",
        article="Different article",
        truncated=False,
    )
    cache = {str(first.url): shared, str(alias.url): shared, str(other.url): distinct}

    articles = article_builder([first, alias, other], cache)

    assert [(article.title, article.url, article.article) for article in articles] == [
        (first.title, shared.final_url, shared.article),
        (other.title, distinct.final_url, distinct.article),
    ]


def test_skips_candidate_missing_from_cache() -> None:
    assert article_builder([_candidate("missing")], {}) == []
