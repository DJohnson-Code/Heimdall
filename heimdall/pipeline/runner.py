from langchain.agents.structured_output import StructuredOutputError
from langgraph.errors import GraphRecursionError
from openai import APIConnectionError, InternalServerError, RateLimitError

from heimdall.config.topics import DAILY_TOPICS
from heimdall.pipeline.summarize_article import summarize_article
from heimdall.pipeline.article_builder import article_builder
from heimdall.pipeline.digest_entry import digest_entry
from heimdall.schemas.schemas import ArticleCandidate, Digest, FetchedArticle, ResearchResult
from heimdall.agent.research_agent import build_research_agent
from heimdall.db.database import check_db, SessionFactory
from heimdall.db.sent_articles import previously_sent_articles


def run() -> Digest:
    check_db()

    all_candidates: list[ArticleCandidate] = []
    tracked_urls: set[str] = set()
    article_cache: dict[str, FetchedArticle] = {}
    successful_topics: int = 0

    for topic in DAILY_TOPICS:
        heimdall = build_research_agent(article_cache)
        print(f"Researching topic: {topic.name}")

        try:
            result = heimdall.invoke({
                "messages": [{
                    "role": "user",
                    "content": (
                        f"Topic: {topic.name}\n"
                        f"Maximum final candidates: {topic.max_articles}"
                    ),
                }]
            }, config={"recursion_limit": 100})
        except (
            APIConnectionError,
            InternalServerError,
            RateLimitError,
            TimeoutError,
            StructuredOutputError,
            GraphRecursionError,
        ) as exc:
            print(f"[warn] Research failed for {topic.name}: {exc}")
            continue

        research_result = result.get("structured_response")
        if not isinstance(research_result, ResearchResult):
            print(f"[warn] No valid research result for {topic.name}")
            continue

        successful_topics += 1
        print(f"Finished topic: {topic.name}")

        for candidate in research_result.candidates[:topic.max_articles]:
            url = str(candidate.url)

            if url in tracked_urls:
                continue

            tracked_urls.add(url)
            all_candidates.append(candidate)

    if successful_topics == 0:
        raise RuntimeError("No research topic completed successfully")

    news_articles = article_builder(all_candidates, article_cache)
    print(f"[debug] NewsArticles built: {len(news_articles)}")

    news_article_urls = [str(article.url) for article in news_articles]

    with SessionFactory() as session:
        sent_urls = previously_sent_articles(session, news_article_urls)
    print(f"[debug] Previously sent articles found: {len(sent_urls)}")

    fresh_articles = [
        article for article in news_articles
        if str(article.url) not in sent_urls
    ]
    print(f"[debug] Unsent articles remaining: {len(fresh_articles)}")

    processed_articles = summarize_article(fresh_articles)

    return digest_entry(processed_articles)




        
