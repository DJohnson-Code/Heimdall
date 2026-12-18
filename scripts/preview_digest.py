"""Render heimdall/templates/digest.html with mock data and print the HTML.

Usage:
    poetry run python scripts/preview_digest.py > /tmp/heimdall-digest.html

Then open /tmp/heimdall-digest.html in a browser. This does not run the
research pipeline, touch the database, or send any email.
"""

from datetime import date, datetime, timezone
from uuid import UUID

from jinja2 import Environment, PackageLoader, select_autoescape

from heimdall.schemas.schemas import Digest, DigestEntry


def _entry(n: int, category: str, title: str, summary: str, score: int) -> DigestEntry:
    return DigestEntry(
        article_id=UUID(int=n),
        title=title,
        publisher="Example Tech Blog",
        summary=summary,
        article_url=f"https://example.com/articles/{n}?ref=digest&utm=preview",
        category=category,
        published_at=datetime(2026, 12, 16, 14, 30, tzinfo=timezone.utc),
        relevance_score=score,
    )


def mock_digest() -> Digest:
    return Digest(
        date=date(2026, 12, 17),
        entries={
            "AI": [
                _entry(
                    1,
                    "AI",
                    "Open-weight model matches frontier benchmarks at a fraction of the cost",
                    "A new open-weight release closes much of the gap with proprietary models "
                    "on coding and reasoning benchmarks, with lower inference costs for "
                    "teams that self-host.",
                    92,
                ),
                # HTML-like text to confirm autoescaping.
                _entry(
                    2,
                    "AI",
                    'Why <script>alert("x")</script> & "quotes" belong in a title test',
                    "Summary with <b>markup</b> & an ampersand should render as literal text, "
                    "not as formatting.",
                    81,
                ),
            ],
            "Backend Engineering / Developer Tools": [
                _entry(
                    3,
                    "Backend Engineering / Developer Tools",
                    "How a payments team cut p99 latency by rethinking its connection pools",
                    "The team traced tail latency to pool exhaustion under bursty traffic "
                    "and replaced a fixed-size pool with per-service limits and backpressure.",
                    88,
                ),
            ],
            # A category with no qualifying articles.
            "Tech Markets / IPOs": [],
        },
    )


def main() -> None:
    env = Environment(
        loader=PackageLoader("heimdall", "templates"),
        autoescape=select_autoescape(enabled_extensions=("html",)),
    )
    print(env.get_template("digest.html").render(digest=mock_digest()))


if __name__ == "__main__":
    main()
