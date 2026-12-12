from heimdall.schemas.schemas import ProcessedArticle, DigestEntry, Digest
from datetime import date

MIN_RELEVANCE_SCORE = 75
MAX_ARTICLES_PER_CATEGORY = 2

def article_rank(article: ProcessedArticle): 
    return article.relevance_score, article.published_at

def digest_entry(articles: list[ProcessedArticle]): 
    digested_articles: dict[str, list[ProcessedArticle]] = {}
    digest_entries: dict[str, list[DigestEntry]] = {}

    for article in articles: 
        if article.relevance_score >= MIN_RELEVANCE_SCORE:
            if article.category in digested_articles: 
                digested_articles[article.category].append(article)
            else: 
                digested_articles.update({article.category: [article]})

    for v in digested_articles.values():
        v.sort(key=article_rank, reverse=True)

    for article_category in digested_articles.values():
        for article in article_category[:MAX_ARTICLES_PER_CATEGORY]: 
            entry = DigestEntry(
                article_id=article.article_id,
                title=article.title, 
                publisher=article.publisher, 
                summary=article.summary, 
                article_url=article.url, 
                category=article.category, 
                published_at=article.published_at, 
                relevance_score=article.relevance_score
            )

            if entry.category in digest_entries: 
                digest_entries[entry.category].append(entry)
            else: 
                digest_entries.update({entry.category: [entry]})

    return Digest(date=date.today(), entries=digest_entries)

    
        