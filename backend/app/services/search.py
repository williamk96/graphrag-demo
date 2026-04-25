from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.models import Chunk, Document, DocumentStatus
from backend.app.schemas import SearchResultOut

SEARCHABLE_STATUSES = (
    DocumentStatus.vector_ready,
    DocumentStatus.graph_indexing,
    DocumentStatus.fast_graph_ready,
    DocumentStatus.ai_enriching,
    DocumentStatus.ready,
    DocumentStatus.degraded,
)


def search_documents(db: Session, query: str, domain_ids: list[int] | None = None, limit: int = 8) -> list[SearchResultOut]:
    if not query.strip():
        return []
    stmt = (
        select(Document, Chunk)
        .join(Chunk, Chunk.document_id == Document.id, isouter=True)
        .where(
            Document.status.in_(SEARCHABLE_STATUSES),
            or_(Document.title.ilike(f"%{query}%"), Chunk.text.ilike(f"%{query}%")),
        )
        .order_by(Document.uploaded_at.desc())
        .limit(limit * 3)
    )
    if domain_ids:
        stmt = stmt.where(Document.domain_id.in_(domain_ids))
    rows = db.execute(stmt).all()
    seen_documents: set[int] = set()
    results: list[SearchResultOut] = []
    for document, chunk in rows:
        if document.id in seen_documents:
            continue
        preview = (chunk.text[:220] + "...") if chunk and len(chunk.text) > 220 else (chunk.text if chunk else "")
        results.append(
            SearchResultOut(
                document_id=document.id,
                domain_id=document.domain_id,
                title=document.title,
                filename=document.filename,
                preview=preview,
            )
        )
        seen_documents.add(document.id)
        if len(results) >= limit:
            break
    return results
