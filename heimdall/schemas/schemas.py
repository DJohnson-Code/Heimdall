from datetime import date
from uuid import UUID, uuid4
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl

# ResearchResult (with its nested ArticleCandidate) and ArticleAnalysis are LLM
# output schemas. Pydantic adds class docstrings to the schema the model receives,
# so document those classes with comments to avoid changing the prompt.


class FeedItem(BaseModel): 
    title: str = Field(min_length=1)
    url: HttpUrl
    # Domain taken from the URL; publisher is the name given by the feed.
    source: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    published_at: AwareDatetime
    snippet: str | None = None

    model_config = ConfigDict(extra="forbid")

# The agent copies the FeedItem fields back in its response. url must match the
# original URL passed to fetch_article, which is the article cache key. Otherwise
# article_builder() finds no cached text and skips the article.
class ArticleCandidate(FeedItem):
    selection_reason: str = Field(min_length=1)

    model_config = ConfigDict(extra="forbid")

class ResearchResult(BaseModel): 
    candidates: list[ArticleCandidate]

    model_config = ConfigDict(extra="forbid")
class FetchedArticle(BaseModel): 
    """Full extracted article text, cached under the original RSS URL.

    final_url is the address after redirects and may differ from that key.
    """

    final_url: HttpUrl
    source: str = Field(min_length=1)
    article: str = Field(min_length=1)
    truncated: bool 

    model_config = ConfigDict(extra="forbid")
class NewsArticle(BaseModel): 
    """A selected article joined with its fetched text.

    url is the final URL after redirects, which is used for deduplication and
    sent-history checks. id is regenerated each run, so it can't identify an
    article across runs.
    """

    id: UUID = Field(default_factory=uuid4)
    article: str = Field(min_length=1)
    title: str = Field(min_length=1)
    url: HttpUrl
    publisher: str = Field(min_length=1)
    published_at: AwareDatetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")

class SummaryInput(BaseModel):
    """Article data sent to the summarizer as JSON. Every field here reaches the model."""

    title: str = Field(min_length=1)
    article: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    published_at: AwareDatetime

    model_config = ConfigDict(extra="forbid")
class ArticleAnalysis(BaseModel):
    summary: str = Field(min_length=1) 

    # Keep in sync with the topic names in config/topics.py, which the summarizer
    # prompt lists as the allowed categories.
    category: Literal[
        "AI",
        "Backend Engineering / Developer Tools",
        "Tech Markets / IPOs",
        "Cybersecurity / API Security",
        "General Tech / Tech Business",
    ]

    relevance_score: int = Field(ge=0, le=100)

    model_config = ConfigDict(extra="forbid")
class ProcessedArticle(BaseModel):
    article_id: UUID
    title: str = Field(min_length=1)
    url: HttpUrl
    publisher: str = Field(min_length=1)
    published_at: AwareDatetime
    category: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    relevance_score: int = Field(ge=0, le=100)

    model_config = ConfigDict(extra="forbid")

class DigestEntry(BaseModel):
    article_id: UUID
    title: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    article_url: HttpUrl 
    category: str = Field(min_length=1)
    published_at: AwareDatetime
    relevance_score: int = Field(ge=0, le=100)

    model_config = ConfigDict(extra="forbid")

class Digest(BaseModel):
    date: date
    # Grouped by category, ranked by relevance score and then publication date
    # (highest and newest first). digest_entry() omits categories without
    # qualifying articles.
    entries: dict[str, list[DigestEntry]]
    
    model_config = ConfigDict(extra="forbid")