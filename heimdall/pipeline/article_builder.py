from heimdall.schemas.schemas import ArticleCandidate, FetchedArticle, NewsArticle


def article_builder(
    candidates: list[ArticleCandidate],
    article_cache: dict[str, FetchedArticle],
) -> list[NewsArticle]:

    articles: list[NewsArticle] = []
    seen_final_urls: set[str] = set()

    for candidate in candidates:
        fetched = article_cache.get(str(candidate.url))

        if fetched is None:
            continue

        final_url = str(fetched.final_url)
        if final_url in seen_final_urls:
            continue

        articles.append(
            NewsArticle(
                article=fetched.article,
                title=candidate.title,
                url=fetched.final_url,
                publisher=candidate.publisher,
                published_at=candidate.published_at,
            )
        )
        seen_final_urls.add(final_url)

    return articles