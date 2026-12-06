from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

import config


def normalize_database_url(url: str) -> str:
    """SQLAlchemy 2.0 requires 'postgresql://' rather than 'postgres://'."""
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


# SQLite for local dev; set DATABASE_URL in .env / Render for Neon/Postgres
DATABASE_URL = normalize_database_url(config.DATABASE_URL)

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    # pool_pre_ping + pool_recycle prevent stale connection errors when
    # serverless Postgres (e.g. Neon) suspends idle connections.
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=300,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
