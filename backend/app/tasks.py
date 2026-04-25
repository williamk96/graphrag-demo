from __future__ import annotations

import dramatiq
import redis
from dramatiq.brokers.redis import RedisBroker
from redis.driver_info import DriverInfo
from sqlalchemy import select

from backend.app.config import settings
from backend.app.db import SessionLocal
from backend.app.models import Conversation, Document, DocumentStatus, PipelineJob
from backend.app.services.indexing import normalize_document, persist_chunk_embeddings, persist_policy_controlled_graph
from backend.app.services.jobs import mark_job_complete, mark_job_failed, mark_job_running, update_job_progress
from src.graph_ingest_engine import GraphIngestProgress
from src.llm import chat_text


redis_client = redis.Redis.from_url(
    settings.redis_url,
    driver_info=DriverInfo(name="", lib_version=""),
)
redis_broker = RedisBroker(client=redis_client)
dramatiq.set_broker(redis_broker)


TITLE_SYSTEM_PROMPT = """
Generate a concise conversation title from the user's opening message.
Return plain text only.
Do not use quotes.
Do not use ending punctuation unless required by an acronym or document name.
Keep it under 8 words.
"""


@dramatiq.actor
def enqueue_document_index(document_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.scalars(
            select(PipelineJob).where(PipelineJob.document_id == document_id).order_by(PipelineJob.created_at.desc())
        ).first()
        if job is None:
            return
        document = db.get(Document, document_id)
        if document is None:
            db.delete(job)
            db.commit()
            return
        mark_job_running(db, job.id, stage="normalizing")
        db.refresh(document)
        text, chunks = normalize_document(document)
        document.status = DocumentStatus.text_ready
        db.commit()
        chunk_total = len(chunks)
        update_job_progress(
            db,
            job.id,
            stage="chunking",
            detail=f"Prepared {chunk_total} chunks for indexing.",
            progress_current=chunk_total,
            progress_total=chunk_total,
        )
        update_job_progress(
            db,
            job.id,
            stage="embedding",
            detail=f"Embedded 0 of {chunk_total} chunks.",
            progress_current=0,
            progress_total=chunk_total,
        )

        def report_embedding_progress(current: int, total: int) -> None:
            update_job_progress(
                db,
                job.id,
                stage="embedding",
                detail=f"Embedded {current} of {total} chunks.",
                progress_current=current,
                progress_total=total,
            )

        persist_chunk_embeddings(db, document, chunks, progress_callback=report_embedding_progress)
        document.status = DocumentStatus.vector_ready
        db.commit()
        update_job_progress(
            db,
            job.id,
            stage="graph_indexing",
            detail=f"Indexed graph for 0 of {chunk_total} chunks.",
            progress_current=0,
            progress_total=chunk_total,
            progress_detail=f"ext=0/{chunk_total} wr=0/{chunk_total} fail=0",
            document_status=DocumentStatus.graph_indexing,
        )

        def report_graph_progress(progress: GraphIngestProgress) -> None:
            update_job_progress(
                db,
                job.id,
                stage="graph_indexing",
                detail=f"Indexed graph for {progress.write_completed} of {progress.total_chunks} chunks.",
                progress_current=progress.write_completed,
                progress_total=progress.total_chunks,
                progress_detail=(
                    f"ext={progress.extracted_completed}/{progress.total_chunks} "
                    f"wr={progress.write_completed}/{progress.total_chunks} "
                    f"fail={progress.failed_chunks} "
                    f"back={progress.extraction_backlog} "
                    f"q={progress.write_queue_size}"
                ),
            )

        persist_policy_controlled_graph(db, document, text, chunks, progress_callback=report_graph_progress)
        document.status = DocumentStatus.fast_graph_ready
        db.commit()
        mark_job_complete(db, job.id)
    except Exception as exc:
        if "job" in locals() and job is not None:
            mark_job_failed(db, job.id, str(exc))
        raise
    finally:
        db.close()


@dramatiq.actor
def generate_conversation_title(conversation_id: int, initial_message: str) -> None:
    db = SessionLocal()
    try:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return
        title = chat_text(TITLE_SYSTEM_PROMPT, initial_message).strip()
        conversation.title = title or conversation.title
        conversation.title_status = "ready"
        db.commit()
    except Exception:
        if "conversation" in locals() and conversation is not None:
            conversation.title_status = "ready"
            db.commit()
    finally:
        db.close()
