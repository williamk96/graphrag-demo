from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Chunk, Document, DocumentStatus
from src.embeddings import embed_texts
from src.models import GraphContext, RetrievedChunk
from src.retriever_graph import GraphRetriever


SEARCHABLE_STATUSES = (
    DocumentStatus.vector_ready,
    DocumentStatus.graph_indexing,
    DocumentStatus.fast_graph_ready,
    DocumentStatus.ai_enriching,
    DocumentStatus.ready,
    DocumentStatus.degraded,
)


def retrieve_vector_chunks(
    db: Session,
    question: str,
    *,
    domain_ids: list[int],
    top_k: int = 8,
) -> list[RetrievedChunk]:
    if not domain_ids:
        return []

    query_vector = embed_texts([question])[0]
    distance = Chunk.embedding.cosine_distance(query_vector)
    stmt = (
        select(
            Chunk.chunk_id,
            Chunk.text,
            Document.title.label("doc_id"),
            (1 - distance).label("score"),
        )
        .join(Document, Chunk.document_id == Document.id)
        .where(
            Chunk.domain_id.in_(domain_ids),
            Chunk.embedding.is_not(None),
            Document.status.in_(SEARCHABLE_STATUSES),
        )
        .order_by(distance.asc())
        .limit(top_k)
    )

    rows = db.execute(stmt).all()
    return [
        RetrievedChunk(
            chunk_id=row.chunk_id,
            doc_id=row.doc_id,
            text=row.text,
            score=float(row.score),
        )
        for row in rows
    ]


def retrieve_graph_context(
    question: str,
    *,
    domain_ids: list[int],
    hops: int = 2,
) -> GraphContext:
    if not domain_ids:
        return GraphContext(matched_entities=[], traversed_edges=[], supporting_chunks=[])

    retriever = GraphRetriever()
    try:
        return retriever.retrieve(question, hops=hops, domain_ids=domain_ids)
    finally:
        retriever.store.close()
