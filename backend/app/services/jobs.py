from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentStatus, JobStatus, PipelineJob


def list_jobs(db: Session, domain_id: int | None = None) -> list[PipelineJob]:
    stmt = select(PipelineJob).order_by(PipelineJob.created_at.desc())
    if domain_id is not None:
        stmt = stmt.where(PipelineJob.domain_id == domain_id)
    return list(db.scalars(stmt))


def mark_job_running(db: Session, job_id: int, *, stage: str) -> PipelineJob:
    job = db.get(PipelineJob, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} not found")
    job.status = JobStatus.running
    job.stage = stage
    job.progress_current = 0
    job.progress_total = None
    job.progress_detail = None
    if job.document_id:
        document = db.get(Document, job.document_id)
        if document is not None:
            document.status = DocumentStatus.graph_indexing if stage == "graph_indexing" else DocumentStatus.indexing
    db.commit()
    db.refresh(job)
    return job


def mark_job_complete(db: Session, job_id: int) -> PipelineJob:
    job = db.get(PipelineJob, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} not found")
    job.status = JobStatus.complete
    job.stage = "complete"
    if job.progress_total is None:
        job.progress_total = max(job.progress_current, 1)
    job.progress_current = job.progress_total
    if job.progress_detail is None:
        job.progress_detail = "Graph indexing complete."
    if job.document_id:
        document = db.get(Document, job.document_id)
        if document is not None:
            document.status = DocumentStatus.ready
    db.commit()
    db.refresh(job)
    return job


def mark_job_failed(db: Session, job_id: int, detail: str) -> PipelineJob:
    job = db.get(PipelineJob, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} not found")
    job.status = JobStatus.failed
    job.stage = "failed"
    job.detail = detail
    if job.document_id:
        document = db.get(Document, job.document_id)
        if document is not None:
            document.status = DocumentStatus.failed
    db.commit()
    db.refresh(job)
    return job


def update_job_progress(
    db: Session,
    job_id: int,
    *,
    stage: str | None = None,
    detail: str | None = None,
    progress_current: int | None = None,
    progress_total: int | None = None,
    progress_detail: str | None = None,
    document_status: DocumentStatus | None = None,
) -> PipelineJob:
    job = db.get(PipelineJob, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} not found")
    if stage is not None:
        job.stage = stage
    if detail is not None:
        job.detail = detail
    if progress_current is not None:
        job.progress_current = progress_current
    if progress_total is not None:
        job.progress_total = progress_total
    if progress_detail is not None:
        job.progress_detail = progress_detail
    if document_status is not None and job.document_id:
        document = db.get(Document, job.document_id)
        if document is not None:
            document.status = document_status
    db.commit()
    db.refresh(job)
    return job


def delete_job(db: Session, job_id: int) -> None:
    job = db.get(PipelineJob, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} not found")
    db.delete(job)
    db.commit()


def clear_jobs(db: Session, *, status: JobStatus | None = None, domain_id: int | None = None) -> int:
    stmt = delete(PipelineJob)
    if status is not None:
        stmt = stmt.where(PipelineJob.status == status)
    if domain_id is not None:
        stmt = stmt.where(PipelineJob.domain_id == domain_id)
    result = db.execute(stmt)
    db.commit()
    return result.rowcount or 0
