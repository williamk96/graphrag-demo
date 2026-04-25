from __future__ import annotations

import queue
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass

from src.canonicalize import canonicalize_entity
from src.extract_graph import extract_graph_from_chunk_with_usage
from src.neo4j_store import Neo4jStore
from src.openai_client import UsageInfo


@dataclass(frozen=True)
class GraphChunkTask:
    doc_id: str
    chunk_id: str
    text: str
    chunk_index: int
    domain_id: int | None = None


@dataclass(frozen=True)
class GraphWriteJob:
    kind: str
    doc_id: str
    chunk_id: str
    text: str
    chunk_index: int
    domain_id: int | None
    entities: list[dict[str, str]]
    relationships: list[dict[str, str]]


@dataclass(frozen=True)
class GraphExtractionOutcome:
    doc_id: str
    chunk_id: str
    domain_id: int | None
    entities: list[dict[str, str]]
    relationships: list[dict[str, str]]
    usage: UsageInfo
    error: str | None = None


@dataclass(frozen=True)
class GraphIngestProgress:
    total_chunks: int
    extracted_completed: int
    write_completed: int
    failed_chunks: int
    entity_count: int
    relationship_count: int
    extraction_backlog: int
    write_queue_size: int


@dataclass(frozen=True)
class GraphIngestResult:
    total_chunks: int
    extracted_completed: int
    write_completed: int
    failed_chunks: int
    entity_count: int
    relationship_count: int
    elapsed_seconds: float
    usage: UsageInfo
    failed_chunk_details: list[tuple[str, str, str]]


GraphProgressCallback = Callable[[GraphIngestProgress], None]

_constraints_lock = threading.Lock()
_constraints_ready = False


def safe_rel_type(value: str) -> str:
    allowed = {
        "RELATES_TO",
        "DEPENDS_ON",
        "OWNED_BY",
        "AFFECTS",
        "PART_OF",
        "REPORTED_IN",
        "MITIGATES",
        "DUPLICATES",
        "GAPS",
        "FUNDED_BY",
        "ALIGNED_TO",
        "SUPERSEDES",
        "IMPLEMENTS",
        "CONFLICTS_WITH",
        "ASSIGNS_RESPONSIBILITY_TO",
        "RECOMMENDS",
        "CORRECTIVE_ACTION_FOR",
        "OWNED_ACTION_BY",
        "RECURS_WITH",
    }
    return value if value in allowed else "RELATES_TO"


class _ProgressTracker:
    def __init__(self, *, total_chunks: int) -> None:
        self.total_chunks = total_chunks
        self.lock = threading.Lock()
        self.extracted_completed = 0
        self.write_completed = 0
        self.failed_chunks = 0
        self.entity_count = 0
        self.relationship_count = 0

    def record_extraction(self, *, failed: bool) -> None:
        with self.lock:
            self.extracted_completed += 1
            if failed:
                self.failed_chunks += 1

    def record_write(self, *, entities: int, relationships: int) -> None:
        with self.lock:
            self.write_completed += 1
            self.entity_count += entities
            self.relationship_count += relationships

    def snapshot(self, *, extraction_backlog: int, write_queue_size: int) -> GraphIngestProgress:
        with self.lock:
            return GraphIngestProgress(
                total_chunks=self.total_chunks,
                extracted_completed=self.extracted_completed,
                write_completed=self.write_completed,
                failed_chunks=self.failed_chunks,
                entity_count=self.entity_count,
                relationship_count=self.relationship_count,
                extraction_backlog=extraction_backlog,
                write_queue_size=write_queue_size,
            )


class _UsageTracker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0

    def record(self, usage: UsageInfo) -> None:
        with self.lock:
            self.input_tokens += usage.input_tokens
            self.output_tokens += usage.output_tokens
            self.total_tokens += usage.total_tokens

    def snapshot(self) -> UsageInfo:
        with self.lock:
            return UsageInfo(
                input_tokens=self.input_tokens,
                output_tokens=self.output_tokens,
                total_tokens=self.total_tokens,
            )


def _ensure_constraints() -> None:
    global _constraints_ready
    if _constraints_ready:
        return
    with _constraints_lock:
        if _constraints_ready:
            return
        store = Neo4jStore()
        try:
            store.create_constraints()
        finally:
            store.close()
        _constraints_ready = True


def _extract_chunk(task: GraphChunkTask) -> GraphExtractionOutcome:
    result, usage = extract_graph_from_chunk_with_usage(task.text)
    entities = [
        {
            "canonical_name": canonicalize_entity(entity.name, entity.aliases),
            "entity_type": entity.entity_type,
        }
        for entity in result.entities
    ]
    relationships = [
        {
            "source": canonicalize_entity(rel.source),
            "target": canonicalize_entity(rel.target),
            "rel_type": safe_rel_type(rel.rel_type),
            "evidence": rel.evidence,
        }
        for rel in result.relationships
    ]
    return GraphExtractionOutcome(
        doc_id=task.doc_id,
        chunk_id=task.chunk_id,
        domain_id=task.domain_id,
        entities=entities,
        relationships=relationships,
        usage=usage,
    )


def _run_extraction_task(task: GraphChunkTask) -> tuple[GraphChunkTask, GraphExtractionOutcome | None, str | None]:
    try:
        return task, _extract_chunk(task), None
    except Exception as exc:
        return task, None, str(exc)


def _build_write_job(task: GraphChunkTask, outcome: GraphExtractionOutcome) -> GraphWriteJob:
    return GraphWriteJob(
        kind="chunk_with_graph",
        doc_id=task.doc_id,
        chunk_id=task.chunk_id,
        text=task.text,
        chunk_index=task.chunk_index,
        domain_id=task.domain_id,
        entities=outcome.entities,
        relationships=outcome.relationships,
    )


def _writer_loop(
    *,
    write_queue: queue.Queue[GraphWriteJob | None],
    progress: _ProgressTracker,
    fatal_errors: list[BaseException],
) -> None:
    store = Neo4jStore()
    try:
        while True:
            job = write_queue.get()
            try:
                if job is None:
                    return
                store.write_chunk_payload(
                    doc_id=job.doc_id,
                    chunk_id=job.chunk_id,
                    text=job.text,
                    chunk_index=job.chunk_index,
                    domain_id=job.domain_id,
                    entities=job.entities,
                    relationships=job.relationships,
                )
                progress.record_write(
                    entities=len(job.entities),
                    relationships=len(job.relationships),
                )
            finally:
                write_queue.task_done()
    except BaseException as exc:
        fatal_errors.append(exc)
    finally:
        store.close()


def ingest_graph_chunks(
    tasks: list[GraphChunkTask],
    *,
    extract_workers: int,
    write_workers: int,
    queue_size: int | None = None,
    delete_existing: bool = True,
    progress_callback: GraphProgressCallback | None = None,
) -> GraphIngestResult:
    if not tasks:
        return GraphIngestResult(
            total_chunks=0,
            extracted_completed=0,
            write_completed=0,
            failed_chunks=0,
            entity_count=0,
            relationship_count=0,
            elapsed_seconds=0.0,
            usage=UsageInfo(),
            failed_chunk_details=[],
        )

    if extract_workers < 1:
        raise ValueError("extract_workers must be at least 1")
    if write_workers < 1:
        raise ValueError("write_workers must be at least 1")

    _ensure_constraints()

    if delete_existing:
        setup_store = Neo4jStore()
        try:
            seen_documents: set[tuple[str, int | None]] = set()
            for task in tasks:
                key = (task.doc_id, task.domain_id)
                if key in seen_documents:
                    continue
                setup_store.delete_document_payload(task.doc_id, domain_id=task.domain_id)
                seen_documents.add(key)
        finally:
            setup_store.close()

    max_queue_size = queue_size if queue_size is not None else max(write_workers * 8, extract_workers * 4)
    if max_queue_size < 1:
        raise ValueError("queue_size must be at least 1")

    progress = _ProgressTracker(total_chunks=len(tasks))
    usage = _UsageTracker()
    write_queue: queue.Queue[GraphWriteJob | None] = queue.Queue(maxsize=max_queue_size)
    fatal_errors: list[BaseException] = []
    failed_chunk_details: list[tuple[str, str, str]] = []
    writer_threads: list[threading.Thread] = []

    for writer_idx in range(write_workers):
        thread = threading.Thread(
            target=_writer_loop,
            kwargs={
                "write_queue": write_queue,
                "progress": progress,
                "fatal_errors": fatal_errors,
            },
            name=f"graph-writer-{writer_idx + 1}",
            daemon=True,
        )
        thread.start()
        writer_threads.append(thread)

    def emit_progress(extraction_backlog: int) -> None:
        if progress_callback is None:
            return
        progress_callback(
            progress.snapshot(
                extraction_backlog=extraction_backlog,
                write_queue_size=write_queue.qsize(),
            )
        )

    start_time = time.perf_counter()
    pending: set[Future[tuple[GraphChunkTask, GraphExtractionOutcome | None, str | None]]] = set()

    def submit_write(job: GraphWriteJob) -> None:
        while True:
            if fatal_errors:
                raise RuntimeError("Neo4j writer failed") from fatal_errors[0]
            try:
                write_queue.put(job, timeout=0.2)
                return
            except queue.Full:
                emit_progress(len(pending))
                continue

    def drain_completed(block: bool) -> None:
        nonlocal pending
        while pending:
            done, not_done = wait(
                pending,
                timeout=None if block else 0,
                return_when=FIRST_COMPLETED,
            )
            if not done:
                break
            pending = set(not_done)
            remaining_backlog = len(pending)
            for future in done:
                task, outcome, error_text = future.result()
                if error_text is not None:
                    failed_chunk_details.append((task.doc_id, task.chunk_id, error_text))
                    submit_write(
                        GraphWriteJob(
                            kind="chunk_only",
                            doc_id=task.doc_id,
                            chunk_id=task.chunk_id,
                            text=task.text,
                            chunk_index=task.chunk_index,
                            domain_id=task.domain_id,
                            entities=[],
                            relationships=[],
                        )
                    )
                    progress.record_extraction(failed=True)
                    emit_progress(remaining_backlog)
                    remaining_backlog = max(0, remaining_backlog - 1)
                    continue

                usage.record(outcome.usage)
                submit_write(_build_write_job(task, outcome))
                progress.record_extraction(failed=False)
                emit_progress(remaining_backlog)
                remaining_backlog = max(0, remaining_backlog - 1)

    try:
        with ThreadPoolExecutor(max_workers=extract_workers, thread_name_prefix="graph-extract") as executor:
            for task in tasks:
                pending.add(executor.submit(_run_extraction_task, task))
                if len(pending) >= extract_workers * 2:
                    drain_completed(block=False)
                if fatal_errors:
                    raise RuntimeError("Neo4j writer failed") from fatal_errors[0]
            drain_completed(block=True)
    finally:
        sentinels_enqueued = 0
        while sentinels_enqueued < write_workers:
            try:
                write_queue.put(None, timeout=0.2)
                sentinels_enqueued += 1
            except queue.Full:
                emit_progress(len(pending))
                continue
        for thread in writer_threads:
            thread.join()

    if fatal_errors:
        raise RuntimeError("Neo4j writer failed") from fatal_errors[0]

    write_queue.join()
    elapsed_seconds = time.perf_counter() - start_time
    emit_progress(0)
    snapshot = progress.snapshot(extraction_backlog=0, write_queue_size=write_queue.qsize())
    return GraphIngestResult(
        total_chunks=snapshot.total_chunks,
        extracted_completed=snapshot.extracted_completed,
        write_completed=snapshot.write_completed,
        failed_chunks=snapshot.failed_chunks,
        entity_count=snapshot.entity_count,
        relationship_count=snapshot.relationship_count,
        elapsed_seconds=elapsed_seconds,
        usage=usage.snapshot(),
        failed_chunk_details=failed_chunk_details,
    )
