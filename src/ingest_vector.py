from __future__ import annotations

import argparse
import queue
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass

from src.chunking import chunk_text
from src.config import get_settings
from src.embeddings import embed_texts_with_usage
from src.models import Chunk
from src.paths import TEXT_CORPUS_DIR, VECTOR_STORE_PATH
from src.pricing import UsageMetrics, estimate_cost
from src.utils import load_text_files
from src.vector_store import LocalVectorStore
from src.openai_client import UsageInfo


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the local vector store from a text corpus.")
    parser.add_argument(
        "--input-dir",
        default=str(TEXT_CORPUS_DIR),
        help="Directory containing .txt files to ingest",
    )
    parser.add_argument(
        "--store-path",
        default=str(VECTOR_STORE_PATH),
        help="Output path for the local vector store JSON",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of documents to ingest",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print document and chunk counts without embedding or writing the store",
    )
    parser.add_argument(
        "--embed-workers",
        type=int,
        default=6,
        help="Number of concurrent embedding workers to use",
    )
    parser.add_argument(
        "--write-workers",
        type=int,
        default=1,
        help="Number of store writer workers to use; only 1 is currently supported",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=16,
        help="Number of chunks to send per embedding request",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=None,
        help="Maximum number of queued vector write jobs before backpressure applies",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=10,
        help="Refresh the live progress line every N completed chunks",
    )
    parser.add_argument(
        "--show-usage-costs",
        action="store_true",
        help="Print final usage and estimated OpenAI-reference cost totals",
    )
    return parser.parse_args()


@dataclass(frozen=True)
class ChunkBatchTask:
    chunks: list[Chunk]


@dataclass(frozen=True)
class VectorWriteJob:
    records: list[dict]


@dataclass(frozen=True)
class BatchUsage:
    chunk_count: int
    usage: UsageInfo


class ProgressTracker:
    def __init__(self, *, total_chunks: int, progress_every: int) -> None:
        self.total_chunks = total_chunks
        self.progress_every = max(1, progress_every)
        self.lock = threading.Lock()
        self.embedded_completed = 0
        self.written_completed = 0
        self.failed_chunks = 0
        self.last_status_length = 0
        self.last_reported_embedded = 0

    def record_embeddings(self, *, completed: int, failed: int) -> None:
        with self.lock:
            self.embedded_completed += completed
            self.failed_chunks += failed

    def should_report(self) -> bool:
        with self.lock:
            should_report = (
                self.embedded_completed == self.total_chunks
                or self.embedded_completed - self.last_reported_embedded >= self.progress_every
            )
            if should_report:
                self.last_reported_embedded = self.embedded_completed
            return should_report

    def record_write(self, *, count: int) -> None:
        with self.lock:
            self.written_completed += count

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return {
                "total_chunks": self.total_chunks,
                "embedded_completed": self.embedded_completed,
                "written_completed": self.written_completed,
                "failed_chunks": self.failed_chunks,
            }

    def update_status_length(self, length: int) -> None:
        with self.lock:
            self.last_status_length = length

    def get_status_length(self) -> int:
        with self.lock:
            return self.last_status_length


class UsageTracker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self.embedded_chunks = 0

    def record(self, usage: UsageInfo, chunk_count: int) -> None:
        with self.lock:
            self.requests += 1
            self.input_tokens += usage.input_tokens
            self.output_tokens += usage.output_tokens
            self.total_tokens += usage.total_tokens
            self.embedded_chunks += chunk_count

    def snapshot(self) -> tuple[UsageMetrics, int]:
        with self.lock:
            return (
                UsageMetrics(
                    requests=self.requests,
                    input_tokens=self.input_tokens,
                    output_tokens=self.output_tokens,
                    total_tokens=self.total_tokens,
                ),
                self.embedded_chunks,
            )

def print_progress(
    progress: ProgressTracker,
    *,
    embed_backlog: int,
    write_queue_size: int,
    final: bool = False,
) -> None:
    snapshot = progress.snapshot()
    status = (
        "[progress] "
        f"emb={snapshot['embedded_completed']}/{snapshot['total_chunks']} "
        f"wr={snapshot['written_completed']}/{snapshot['total_chunks']} "
        f"fail={snapshot['failed_chunks']} "
        f"back={embed_backlog} "
        f"q={write_queue_size}"
    )
    padded_status = status.ljust(progress.get_status_length())
    print(f"\r{padded_status}", end="\n" if final else "", flush=True)
    progress.update_status_length(len(status))


def build_chunk_batches(chunks: list[Chunk], batch_size: int) -> list[ChunkBatchTask]:
    return [
        ChunkBatchTask(chunks=chunks[idx : idx + batch_size])
        for idx in range(0, len(chunks), batch_size)
    ]


def embed_chunk_batch(task: ChunkBatchTask) -> tuple[list[dict], UsageInfo]:
    result = embed_texts_with_usage([chunk.text for chunk in task.chunks])
    records = [
        {
            "chunk_id": chunk.chunk_id,
            "doc_id": chunk.doc_id,
            "text": chunk.text,
            "vector": vector,
        }
        for chunk, vector in zip(task.chunks, result.vectors, strict=True)
    ]
    return records, result.usage


def writer_loop(
    *,
    store: LocalVectorStore,
    write_queue: queue.Queue[VectorWriteJob | None],
    progress: ProgressTracker,
    fatal_errors: list[BaseException],
) -> None:
    try:
        while True:
            job = write_queue.get()
            try:
                if job is None:
                    return
                store.add_records(job.records)
                progress.record_write(count=len(job.records))
            finally:
                write_queue.task_done()
    except BaseException as exc:
        fatal_errors.append(exc)


def _run_embedding_task(
    task: ChunkBatchTask,
) -> tuple[ChunkBatchTask, list[dict] | None, UsageInfo | None, str | None]:
    try:
        records, usage = embed_chunk_batch(task)
        return task, records, usage, None
    except Exception as exc:
        return task, None, None, str(exc)


def main() -> None:
    args = parse_args()
    if args.embed_workers < 1:
        raise SystemExit("--embed-workers must be at least 1")
    if args.write_workers != 1:
        raise SystemExit("--write-workers currently only supports the value 1")
    if args.batch_size < 1:
        raise SystemExit("--batch-size must be at least 1")
    if args.progress_every < 1:
        raise SystemExit("--progress-every must be at least 1")

    settings = get_settings()
    docs = load_text_files(args.input_dir)
    if args.limit is not None:
        docs = docs[: args.limit]
    if not docs:
        raise SystemExit(f"No .txt files found in {args.input_dir}")

    store = LocalVectorStore(store_path=args.store_path)
    doc_count = len(docs)
    docs_with_chunks: list[tuple[str, list[Chunk]]] = []
    chunk_count = 0

    for doc_id, text in docs:
        chunks = chunk_text(
            doc_id=doc_id,
            text=text,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        docs_with_chunks.append((doc_id, chunks))
        chunk_count += len(chunks)

    if args.dry_run:
        for doc_idx, (doc_id, chunks) in enumerate(docs_with_chunks, start=1):
            print(f"[doc {doc_idx}/{doc_count}] {doc_id} -> {len(chunks)} chunks")
        print(f"[done] dry run complete: docs={doc_count}, chunks={chunk_count}")
        return

    queue_size = args.queue_size if args.queue_size is not None else args.embed_workers * 4
    if queue_size < 1:
        raise SystemExit("--queue-size must be at least 1")

    progress = ProgressTracker(total_chunks=chunk_count, progress_every=args.progress_every)
    usage_tracker = UsageTracker()
    failed_chunks: list[tuple[str, str, str]] = []
    write_queue: queue.Queue[VectorWriteJob | None] = queue.Queue(maxsize=queue_size)
    fatal_errors: list[BaseException] = []
    writer_thread = threading.Thread(
        target=writer_loop,
        kwargs={
            "store": store,
            "write_queue": write_queue,
            "progress": progress,
            "fatal_errors": fatal_errors,
        },
        name="vector-store-writer",
        daemon=True,
    )
    writer_thread.start()

    pending: set[Future[tuple[ChunkBatchTask, list[dict] | None, UsageInfo | None, str | None]]] = set()
    future_batch_sizes: dict[
        Future[tuple[ChunkBatchTask, list[dict] | None, UsageInfo | None, str | None]], int
    ] = {}
    interrupted = False
    start_time = time.perf_counter()
    executor = ThreadPoolExecutor(max_workers=args.embed_workers, thread_name_prefix="embed")

    def _submit_write(job: VectorWriteJob) -> None:
        while True:
            if fatal_errors:
                raise RuntimeError("Vector store writer failed") from fatal_errors[0]
            try:
                write_queue.put(job, timeout=0.2)
                return
            except queue.Full:
                continue

    def _pending_chunk_count() -> int:
        return sum(future_batch_sizes.values())

    def _drain_completed(block: bool) -> None:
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
            remaining_backlog = _pending_chunk_count()
            for future in done:
                batch_size = future_batch_sizes.pop(future, 0)
                if future.cancelled():
                    remaining_backlog = max(0, remaining_backlog - batch_size)
                    continue

                task, records, usage, error_text = future.result()
                if error_text is not None:
                    for chunk in task.chunks:
                        failed_chunks.append((chunk.doc_id, chunk.chunk_id, error_text))
                    progress.record_embeddings(completed=len(task.chunks), failed=len(task.chunks))
                    if progress.should_report():
                        print_progress(
                            progress,
                            embed_backlog=remaining_backlog,
                            write_queue_size=write_queue.qsize(),
                        )
                    remaining_backlog = max(0, remaining_backlog - batch_size)
                    continue

                _submit_write(VectorWriteJob(records=records))
                if usage is not None:
                    usage_tracker.record(usage, len(task.chunks))
                progress.record_embeddings(completed=len(task.chunks), failed=0)
                if progress.should_report():
                    print_progress(
                        progress,
                        embed_backlog=remaining_backlog,
                        write_queue_size=write_queue.qsize(),
                    )
                remaining_backlog = max(0, remaining_backlog - batch_size)

    try:
        for doc_idx, (doc_id, chunks) in enumerate(docs_with_chunks, start=1):
            print(f"[doc {doc_idx}/{doc_count}] {doc_id} -> {len(chunks)} chunks")
            for task in build_chunk_batches(chunks, args.batch_size):
                future = executor.submit(_run_embedding_task, task)
                pending.add(future)
                future_batch_sizes[future] = len(task.chunks)
                if len(pending) >= args.embed_workers * 2:
                    _drain_completed(block=False)
                if fatal_errors:
                    raise RuntimeError("Vector store writer failed") from fatal_errors[0]

        _drain_completed(block=True)
    except KeyboardInterrupt:
        interrupted = True
        executor.shutdown(wait=False, cancel_futures=True)
        for future in list(pending):
            if future.cancel():
                future_batch_sizes.pop(future, None)
                pending.remove(future)
        _drain_completed(block=False)
    finally:
        if not interrupted:
            executor.shutdown(wait=True, cancel_futures=False)
        if interrupted:
            print("\n[warn] interrupt received; saving completed vector records before exit")
        while True:
            if fatal_errors:
                break
            try:
                write_queue.put(None, timeout=0.2)
                break
            except queue.Full:
                _drain_completed(block=False)
                continue
        writer_thread.join()

    if fatal_errors:
        raise RuntimeError("Vector store writer failed") from fatal_errors[0]

    write_queue.join()
    elapsed = time.perf_counter() - start_time
    print_progress(progress, embed_backlog=0, write_queue_size=write_queue.qsize(), final=True)
    snapshot = progress.snapshot()

    store.save()
    if args.show_usage_costs:
        usage, embedded_chunks = usage_tracker.snapshot()
        estimate = estimate_cost(settings.embedding_model, usage)
        print("[usage] vector ingest")
        print(f"  embedding_model={settings.embedding_model}")
        print(f"  embedding_requests={usage.requests}")
        print(f"  embedding_tokens={usage.total_tokens or usage.input_tokens}")
        print(f"  embedded_chunks={embedded_chunks}")
        if usage.requests:
            print(f"  average_batch_size={embedded_chunks / usage.requests:.2f}")
        if estimate.estimated_cost_usd is None:
            print(f"  estimated_embedding_cost_usd=unknown ({estimate.reason})")
        else:
            print(f"  estimated_embedding_cost_usd={estimate.estimated_cost_usd:.6f}")
    if interrupted:
        print(
            "[done] partial vector store saved: "
            f"docs={doc_count}, chunks={snapshot['written_completed']}, "
            f"failed_chunks={len(failed_chunks)}, elapsed={elapsed:.1f}s, path={args.store_path}"
        )
        raise SystemExit(130)

    if failed_chunks:
        print("[warn] sample failures:")
        for doc_id, chunk_id, error in failed_chunks[:10]:
            print(f"  - doc={doc_id} chunk={chunk_id} error={error}")

    print(
        f"[done] vector store created: docs={doc_count}, chunks={snapshot['written_completed']}, "
        f"failed_chunks={len(failed_chunks)}, elapsed={elapsed:.1f}s, path={args.store_path}"
    )


if __name__ == "__main__":
    main()
