from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
import shutil

from fastapi import HTTPException, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentStatus, Domain, PipelineJob
from backend.app.config import settings
from backend.app.services.storage import document_derivative_paths, save_uploaded_file
from src.neo4j_store import Neo4jStore
from src.ontology import default_counter_uas_ontology, ontology_to_json


def _content_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def normalize_domain_slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", value.strip().lower())
    normalized = re.sub(r"-{2,}", "-", normalized).strip("-")
    if not normalized:
        raise HTTPException(status_code=400, detail="Domain slug is required")
    return normalized


def get_or_create_domain(db: Session, slug: str) -> Domain:
    slug = normalize_domain_slug(slug)
    domain = db.scalar(select(Domain).where(Domain.slug == slug))
    if domain is not None:
        return domain
    ontology = default_counter_uas_ontology()
    domain = Domain(
        slug=slug,
        name=slug.replace("-", " ").title(),
        ontology_json=ontology_to_json(ontology),
        ontology_version=ontology.version,
    )
    db.add(domain)
    db.commit()
    db.refresh(domain)
    return domain


def create_domain(db: Session, slug: str) -> Domain:
    normalized_slug = normalize_domain_slug(slug)
    existing = db.scalar(select(Domain).where(Domain.slug == normalized_slug))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Domain already exists")
    ontology = default_counter_uas_ontology()
    domain = Domain(
        slug=normalized_slug,
        name=normalized_slug.replace("-", " ").title(),
        ontology_json=ontology_to_json(ontology),
        ontology_version=ontology.version,
    )
    db.add(domain)
    db.commit()
    db.refresh(domain)
    return domain


def update_domain(db: Session, domain_id: int, *, name: str | None = None, slug: str | None = None) -> Domain:
    domain = db.get(Domain, domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")

    next_name = name.strip() if name is not None else domain.name
    if not next_name:
        raise HTTPException(status_code=400, detail="Domain name is required")

    next_slug = normalize_domain_slug(slug) if slug is not None else domain.slug
    name_conflict = db.scalar(select(Domain).where(Domain.name == next_name, Domain.id != domain.id))
    if name_conflict is not None:
        raise HTTPException(status_code=409, detail="Domain name already exists")
    slug_conflict = db.scalar(select(Domain).where(Domain.slug == next_slug, Domain.id != domain.id))
    if slug_conflict is not None:
        raise HTTPException(status_code=409, detail="Domain handle already exists")

    old_slug = domain.slug
    if next_slug != old_slug:
        _move_domain_storage(old_slug, next_slug)
        _rewrite_document_storage_paths(db, domain.id, old_slug, next_slug)

    domain.name = next_name
    domain.slug = next_slug
    db.commit()
    db.refresh(domain)
    return domain


def _move_domain_storage(old_slug: str, next_slug: str) -> None:
    for folder in ("raw", "normalized", "processed"):
        source = settings.app_storage_root / folder / old_slug
        target = settings.app_storage_root / folder / next_slug
        if not source.exists():
            continue
        if target.exists() and any(target.iterdir()):
            raise HTTPException(status_code=409, detail=f"Storage already exists for handle '{next_slug}'")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.rmdir()
        shutil.move(str(source), str(target))


def _rewrite_document_storage_paths(db: Session, domain_id: int, old_slug: str, next_slug: str) -> None:
    old_root = settings.app_storage_root / "raw" / old_slug
    next_root = settings.app_storage_root / "raw" / next_slug
    documents = list(db.scalars(select(Document).where(Document.domain_id == domain_id)))
    for document in documents:
        storage_path = Path(document.storage_path)
        try:
            relative_path = storage_path.relative_to(old_root)
        except ValueError:
            continue
        document.storage_path = str(next_root / relative_path)


async def create_documents_from_uploads(db: Session, domain_slug: str, files: list[UploadFile]) -> list[Document]:
    domain = get_or_create_domain(db, domain_slug)
    documents: list[Document] = []
    for upload in files:
        existing = db.scalar(
            select(Document).where(
                Document.domain_id == domain.id,
                Document.filename == upload.filename,
            )
        )
        if existing is not None:
            delete_document(db, existing.id)
            domain = get_or_create_domain(db, domain_slug)
        stored_path = await save_uploaded_file(domain.slug, upload)
        document = Document(
            domain_id=domain.id,
            title=Path(upload.filename).stem,
            filename=upload.filename,
            storage_path=str(stored_path),
            content_hash=_content_hash(stored_path),
            status=DocumentStatus.uploaded,
        )
        db.add(document)
        db.flush()
        db.add(PipelineJob(domain_id=domain.id, document_id=document.id, stage="queued"))
        documents.append(document)
    db.commit()
    for document in documents:
        db.refresh(document)
    return documents


def get_document_or_404(db: Session, document_id: int) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


def delete_document(db: Session, document_id: int) -> None:
    document = get_document_or_404(db, document_id)
    storage_path = Path(document.storage_path)
    derivative_paths = document_derivative_paths(document.domain.slug, document.filename)
    doc_id = document.title

    store = Neo4jStore()
    try:
        store.delete_document_payload(doc_id, domain_id=document.domain_id)
    finally:
        store.close()

    db.execute(delete(PipelineJob).where(PipelineJob.document_id == document.id))
    db.delete(document)
    db.commit()

    if storage_path.exists():
        storage_path.unlink()
    for path in derivative_paths:
        if path.exists():
            path.unlink()
