from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, UTC

from src.chunking import chunk_text
from src.config import get_settings
from src.graph_ingest_engine import GraphChunkTask, GraphIngestProgress, ingest_graph_chunks
from src.neo4j_store import Neo4jStore
from src.paths import GRAPH_INGEST_METADATA_PATH, TEXT_CORPUS_DIR
from src.pricing import estimate_cost
from src.utils import content_hash, load_text_files, read_json_file, write_json_file


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest a text corpus into Neo4j.")
    parser.add_argument("--input-dir", default=str(TEXT_CORPUS_DIR), help="Directory containing .txt files to ingest")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of documents to ingest")
    parser.add_argument("--reset", action="store_true", help="Delete existing graph data before ingesting")
    parser.add_argument("--dry-run", action="store_true", help="Print document and chunk counts without calling the LLM or Neo4j")
    parser.add_argument("--extract-workers", type=int, default=None, help="Number of concurrent chunk extraction workers to use")
    parser.add_argument("--write-workers", type=int, default=None, help="Number of Neo4j writer workers to use")
    parser.add_argument("--queue-size", type=int, default=None, help="Maximum number of queued write jobs before backpressure applies")
    parser.add_argument("--progress-every", type=int, default=10, help="Print aggregate progress every N completed chunk extractions")
    parser.add_argument("--show-usage-costs", action="store_true", help="Print final usage and estimated OpenAI-reference cost totals")
    return parser.parse_args()


@dataclass(frozen=True)
class DocumentPlan:
    doc_id: str
    text: str
    text_hash: str
    mode: str


def print_progress(progress: GraphIngestProgress) -> str:
    return (
        "[progress] "
        f"ext={progress.extracted_completed}/{progress.total_chunks} "
        f"wr={progress.write_completed}/{progress.total_chunks} "
        f"fail={progress.failed_chunks} "
        f"ent={progress.entity_count} "
        f"rel={progress.relationship_count} "
        f"back={progress.extraction_backlog} "
        f"q={progress.write_queue_size}"
    )


def main() -> None:
    args = parse_args()
    if args.progress_every < 1:
        raise SystemExit("--progress-every must be at least 1")

    settings = get_settings()
    docs = load_text_files(args.input_dir)
    if args.limit is not None:
        docs = docs[: args.limit]
    if not docs:
        raise SystemExit(f"No .txt files found in {args.input_dir}")

    metadata_path = GRAPH_INGEST_METADATA_PATH
    metadata = {} if args.reset else read_json_file(metadata_path)
    metadata_docs = metadata.get("docs", {})
    docs_to_process: list[DocumentPlan] = []
    skipped_docs = 0
    changed_docs = 0
    new_docs = 0

    for doc_id, text in docs:
        doc_hash = content_hash(text)
        if args.reset:
            docs_to_process.append(DocumentPlan(doc_id=doc_id, text=text, text_hash=doc_hash, mode="new"))
            new_docs += 1
            continue
        previous = metadata_docs.get(doc_id)
        if previous is None:
            docs_to_process.append(DocumentPlan(doc_id=doc_id, text=text, text_hash=doc_hash, mode="new"))
            new_docs += 1
            continue
        if previous.get("text_hash") == doc_hash:
            skipped_docs += 1
            continue
        docs_to_process.append(DocumentPlan(doc_id=doc_id, text=text, text_hash=doc_hash, mode="changed"))
        changed_docs += 1

    if not args.reset and skipped_docs:
        print(f"[info] incremental graph ingest: new={new_docs}, changed={changed_docs}, skipped={skipped_docs}")

    if args.dry_run:
        total_chunks = 0
        for doc_idx, planned_doc in enumerate(docs_to_process, start=1):
            chunks = chunk_text(
                doc_id=planned_doc.doc_id,
                text=planned_doc.text,
                chunk_size=settings.chunk_size,
                overlap=settings.chunk_overlap,
            )
            total_chunks += len(chunks)
            print(f"[doc {doc_idx}/{len(docs_to_process)}] {planned_doc.doc_id} -> {len(chunks)} chunks")
        print(
            f"[done] dry run complete: docs={len(docs_to_process)}, chunks={total_chunks}, "
            f"new={new_docs}, changed={changed_docs}, skipped={skipped_docs}"
        )
        return

    if not docs_to_process:
        print("[done] graph ingest complete: docs=0, chunks=0, entities=0, relationships=0, failed_chunks=0, elapsed=0.0s")
        return

    tasks: list[GraphChunkTask] = []
    total_chunks = 0
    for planned_doc in docs_to_process:
        chunks = chunk_text(
            doc_id=planned_doc.doc_id,
            text=planned_doc.text,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        total_chunks += len(chunks)
        tasks.extend(
            GraphChunkTask(
                doc_id=chunk.doc_id,
                chunk_id=chunk.chunk_id,
                text=chunk.text,
                chunk_index=chunk.chunk_index,
                domain_id=None,
            )
            for chunk in chunks
        )

    if args.reset:
        print("[info] resetting existing graph data")
        store = Neo4jStore()
        try:
            store.reset()
        finally:
            store.close()
        metadata_docs = {}

    extract_workers = args.extract_workers or settings.graph_extract_workers
    write_workers = args.write_workers or settings.graph_write_workers
    queue_size = args.queue_size or settings.graph_queue_size

    last_reported = -args.progress_every

    def report(progress: GraphIngestProgress) -> None:
        nonlocal last_reported
        if (
            progress.extracted_completed == progress.total_chunks
            or progress.extracted_completed - last_reported >= args.progress_every
        ):
            print(print_progress(progress))
            last_reported = progress.extracted_completed

    result = ingest_graph_chunks(
        tasks,
        extract_workers=extract_workers,
        write_workers=write_workers,
        queue_size=queue_size,
        delete_existing=not args.reset,
        progress_callback=report,
    )

    print(
        "[done] graph ingest complete: "
        f"docs={len(docs_to_process)}, chunks={result.write_completed}, "
        f"entities={result.entity_count}, relationships={result.relationship_count}, "
        f"failed_chunks={result.failed_chunks}, elapsed={result.elapsed_seconds:.1f}s"
    )
    if args.show_usage_costs:
        estimate = estimate_cost(settings.chat_model, result.usage)
        print("[usage] graph ingest")
        print(f"  chat_model={settings.chat_model}")
        print(f"  chat_input_tokens={result.usage.input_tokens}")
        print(f"  chat_output_tokens={result.usage.output_tokens}")
        print(f"  chat_total_tokens={result.usage.total_tokens}")
        if estimate.estimated_cost_usd is None:
            print(f"  estimated_chat_cost_usd=unknown ({estimate.reason})")
        else:
            print(f"  estimated_chat_cost_usd={estimate.estimated_cost_usd:.6f}")
    if result.failed_chunk_details:
        print("[warn] sample failures:")
        for doc_id, chunk_id, error in result.failed_chunk_details[:10]:
            print(f"  - doc={doc_id} chunk={chunk_id} error={error}")

    updated_metadata_docs = {} if args.reset else dict(metadata_docs)
    for planned_doc in docs_to_process:
        updated_metadata_docs[planned_doc.doc_id] = {
            "text_hash": planned_doc.text_hash,
            "last_indexed_at": datetime.now(UTC).isoformat(),
        }
    write_json_file(metadata_path, {"docs": updated_metadata_docs})


if __name__ == "__main__":
    main()
