import os

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from heimdall.db.models import SentArticle


def get_database_url() -> str: 
    url = os.environ.get("DATABASE_URL")

    if not url: 
        raise RuntimeError(
            "The database url is not set. Add it to .env "
            "load_dotenv() needs to run before importing heimdall.db."
        )
    return url

engine = create_engine(get_database_url())
SessionFactory = sessionmaker(bind=engine)

def check_db() -> None:
    try:
        with engine.connect() as conn:
            conn.execute(select(SentArticle.url).limit(0))
    except SQLAlchemyError as exc:
        raise RuntimeError(
            "Cannot query sent_articles. Check DATABASE_URL, read permissions, "
            "and whether the Alembic migrations have been applied."
        ) from exc
