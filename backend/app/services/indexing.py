from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.models import Chunk as DbChunk
from backend.app.models import Document, DocumentStatus, GraphPolicyRecord
from backend.app.services.storage import document_derivative_paths
from src.chunking import chunk_text
from src.embeddings import embed_texts
from src.graph_policy import classify_coverage, evaluate_quality, extract_fast_graph
from src.graph_ingest_engine import GraphChunkTask, GraphIngestProgress, ingest_graph_chunks
from src.models import Chunk as SourceChunk
from src.normalize_pdfs import extract_pdf_text
from src.config import get_settings
from src.neo4j_store import Neo4jStore
from src.ontology import ontology_from_json


EmbeddingProgressCallback = Callable[[int, int], None]
GraphProgressCallback = Callable[[GraphIngestProgress], None]


EMBED_BATCH_SIZE = 32


def _batched(values: list[str], size: int) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def _write_derivatives(document: Document, text: str, chunk_count: int) -> None:
    normalized_path, processed_path, metadata_path = document_derivative_paths(document.domain.slug, document.filename)
    normalized_path.parent.mkdir(parents=True, exist_ok=True)
    processed_path.parent.mkdir(parents=True, exist_ok=True)

    normalized_path.write_text(text + "\n", encoding="utf-8")
    processed_path.write_text(
        json.dumps(
            {
                "doc_id": document.title,
                "document_id": document.id,
                "domain_id": document.domain_id,
                "chunk_count": chunk_count,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    metadata_path.write_text(
        json.dumps(
            {
                "storage_path": document.storage_path,
                "filename": document.filename,
                "title": document.title,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def normalize_document(document: Document) -> tuple[str, list[SourceChunk]]:
    pdf_path = Path(document.storage_path)
    text = extract_pdf_text(pdf_path)
    if not text.strip():
        raise ValueError(f"No extractable text found in {document.filename}")
    settings = get_settings()
    chunks = chunk_text(document.title, text, chunk_size=settings.chunk_size, overlap=settings.chunk_overlap)
    _write_derivatives(document, text, len(chunks))
    return text, chunks


def persist_chunk_embeddings(
    db: Session,
    document: Document,
    chunks: list[SourceChunk],
    *,
    progress_callback: EmbeddingProgressCallback | None = None,
) -> None:
    db.execute(delete(DbChunk).where(DbChunk.document_id == document.id))
    db.flush()
    if not chunks:
        if progress_callback is not None:
            progress_callback(0, 0)
        return

    vectors: list[list[float]] = []
    chunk_texts = [chunk.text for chunk in chunks]
    total_chunks = len(chunks)
    embedded_count = 0
    if progress_callback is not None:
        progress_callback(0, total_chunks)
    for batch in _batched(chunk_texts, EMBED_BATCH_SIZE):
        vectors.extend(embed_texts(batch))
        embedded_count += len(batch)
        if progress_callback is not None:
            progress_callback(embedded_count, total_chunks)

    for chunk, vector in zip(chunks, vectors, strict=True):
        db.add(
            DbChunk(
                document_id=document.id,
                domain_id=document.domain_id,
                chunk_id=chunk.chunk_id,
                chunk_index=chunk.chunk_index,
                text=chunk.text,
                embedding=vector,
            )
        )
    db.flush()


def persist_graph(document: Document, chunks: list[SourceChunk], *, progress_callback: GraphProgressCallback | None = None) -> None:
    settings = get_settings()
    tasks = [
        GraphChunkTask(
            doc_id=document.title,
            chunk_id=chunk.chunk_id,
            text=chunk.text,
            chunk_index=chunk.chunk_index,
            domain_id=document.domain_id,
        )
        for chunk in chunks
    ]

    result = ingest_graph_chunks(
        tasks,
        extract_workers=settings.graph_extract_workers,
        write_workers=settings.graph_write_workers,
        queue_size=settings.graph_queue_size,
        progress_callback=progress_callback,
    )
    if result.failed_chunks:
        sample = "; ".join(
            f"{doc_id}:{chunk_id} -> {error}"
            for doc_id, chunk_id, error in result.failed_chunk_details[:3]
        )
        raise RuntimeError(f"Graph extraction failed for {result.failed_chunks} chunks. {sample}")


def persist_policy_controlled_graph(
    db: Session,
    document: Document,
    text: str,
    chunks: list[SourceChunk],
    *,
    progress_callback: GraphProgressCallback | None = None,
) -> GraphPolicyRecord:
    settings = get_settings()
    ontology = ontology_from_json(document.domain.ontology_json, fallback_name=document.domain.name)
    coverage = classify_coverage(text=text, chunks=chunks, ontology=ontology)

    existing = db.scalar(select(GraphPolicyRecord).where(GraphPolicyRecord.document_id == document.id))
    if existing is not None:
        db.delete(existing)
        db.flush()

    record = GraphPolicyRecord(
        document_id=document.id,
        domain_id=document.domain_id,
        ontology_version=ontology.version,
        coverage_mode=coverage.mode,
        coverage_score=coverage.score,
        graph_disposition="coverage_classified",
        feature_snapshot_json=json.dumps(coverage.features, sort_keys=True),
    )
    db.add(record)
    db.flush()

    store = Neo4jStore()
    try:
        store.delete_document_payload(document.title, domain_id=document.domain_id)
        fast_graph = extract_fast_graph(chunks, ontology, mode=coverage.mode)
        for chunk in chunks:
            store.write_chunk_payload(
                doc_id=document.title,
                chunk_id=chunk.chunk_id,
                text=chunk.text,
                chunk_index=chunk.chunk_index,
                domain_id=document.domain_id,
                ontology_version=ontology.version,
                entities=[],
                relationships=[],
            )
        if fast_graph.entities or fast_graph.relationships:
            store.write_chunk_payload(
                doc_id=document.title,
                chunk_id=chunks[0].chunk_id if chunks else f"{document.id}:empty",
                text=chunks[0].text if chunks else "",
                chunk_index=0,
                domain_id=document.domain_id,
                ontology_version=ontology.version,
                entities=fast_graph.entities,
                relationships=fast_graph.relationships,
            )
    finally:
        store.close()

    token_count = int(coverage.features.get("token_count", 0))
    quality = evaluate_quality(
        coverage_mode=coverage.mode,
        entities=fast_graph.entities,
        relationships=fast_graph.relationships,
        token_count=token_count,
    )
    record.quality_action = quality.action
    record.quality_score = quality.score
    record.quality_snapshot_json = json.dumps(quality.features, sort_keys=True)
    record.elapsed_seconds = fast_graph.elapsed_seconds
    record.extraction_cost_json = json.dumps({"ai_input_tokens": 0, "ai_output_tokens": 0, "ai_total_tokens": 0})
    record.graph_disposition = _graph_disposition(coverage.mode, quality.action)
    db.flush()

    if progress_callback is not None:
        progress_callback(
            GraphIngestProgress(
                total_chunks=len(chunks),
                extracted_completed=len(chunks),
                write_completed=len(chunks),
                failed_chunks=0,
                entity_count=len(fast_graph.entities),
                relationship_count=len(fast_graph.relationships),
                extraction_backlog=0,
                write_queue_size=0,
            )
        )

    if (
        settings.graph_ai_enrichment_enabled
        and coverage.mode in {"light_graph", "full_graph"}
        and quality.action in {"accept", "retry", "escalate"}
    ):
        ai_chunks = chunks[: settings.graph_ai_enrichment_max_chunks]
        persist_graph(document, ai_chunks, progress_callback=progress_callback)
        record.graph_disposition = f"{record.graph_disposition}+ai_enriched"
        db.flush()

    return record


def _graph_disposition(coverage_mode: str, quality_action: str) -> str:
    if coverage_mode == "skip":
        return "vector_only"
    if quality_action == "accept":
        return f"{coverage_mode}_accepted"
    if quality_action == "retry":
        return f"{coverage_mode}_retry_recommended"
    return f"{coverage_mode}_degraded"


def index_document(db: Session, document: Document) -> int:
    text, chunks = normalize_document(document)
    document.status = DocumentStatus.text_ready
    db.commit()
    persist_chunk_embeddings(db, document, chunks)
    document.status = DocumentStatus.vector_ready
    db.commit()
    persist_policy_controlled_graph(db, document, text, chunks)
    document.status = DocumentStatus.fast_graph_ready
    db.commit()
    return len(chunks)
