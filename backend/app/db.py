from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from backend.app.config import settings


engine = create_engine(settings.database_url, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def bootstrap_database() -> None:
    from backend.app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS title VARCHAR(255) DEFAULT 'New Conversation'"))
        connection.execute(text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS title_status VARCHAR(32) DEFAULT 'ready'"))
        connection.execute(text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS citations_json TEXT"))
        connection.execute(text("ALTER TABLE pipeline_jobs ADD COLUMN IF NOT EXISTS progress_current INTEGER DEFAULT 0"))
        connection.execute(text("ALTER TABLE pipeline_jobs ADD COLUMN IF NOT EXISTS progress_total INTEGER"))
        connection.execute(text("ALTER TABLE pipeline_jobs ADD COLUMN IF NOT EXISTS progress_detail TEXT"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'graph_indexing'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'text_ready'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'vector_ready'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'fast_graph_ready'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'ai_enriching'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("DO $$ BEGIN ALTER TYPE documentstatus ADD VALUE IF NOT EXISTS 'degraded'; EXCEPTION WHEN undefined_object THEN NULL; END $$;"))
        connection.execute(text("ALTER TABLE domains ADD COLUMN IF NOT EXISTS ontology_json TEXT"))
        connection.execute(text("ALTER TABLE domains ADD COLUMN IF NOT EXISTS ontology_version INTEGER DEFAULT 1"))


def try_enable_pgvector() -> bool:
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        return True
    except DBAPIError:
        return False


def check_pgvector_enabled() -> bool:
    with engine.connect() as connection:
        enabled = connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
        ).scalar_one()
        return bool(enabled)
