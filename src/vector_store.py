from __future__ import annotations

import json
import numpy as np
from pathlib import Path
from src.embeddings import embed_texts
from src.models import Chunk, RetrievedChunk
from src.paths import VECTOR_STORE_PATH


class LocalVectorStore:
    def __init__(self, store_path: str = str(VECTOR_STORE_PATH)) -> None:
        self.store_path = Path(store_path)
        self.records: list[dict] = []

    def add_chunks(self, chunks: list[Chunk]) -> None:
        texts = [c.text for c in chunks]
        vectors = embed_texts(texts)
        for chunk, vector in zip(chunks, vectors, strict=True):
            self.records.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "doc_id": chunk.doc_id,
                    "text": chunk.text,
                    "vector": vector,
                }
            )

    def save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.store_path.with_suffix(f"{self.store_path.suffix}.tmp")
        temp_path.write_text(json.dumps(self.records), encoding="utf-8")
        temp_path.replace(self.store_path)

    def add_records(self, records: list[dict]) -> None:
        self.records.extend(records)

    def load(self) -> None:
        self.records = json.loads(self.store_path.read_text(encoding="utf-8"))

    def search(self, question: str, top_k: int = 5) -> list[RetrievedChunk]:
        qv = np.array(embed_texts([question])[0], dtype=float)
        scored: list[RetrievedChunk] = []

        for rec in self.records:
            dv = np.array(rec["vector"], dtype=float)
            score = float(np.dot(qv, dv) / (np.linalg.norm(qv) * np.linalg.norm(dv)))
            scored.append(
                RetrievedChunk(
                    chunk_id=rec["chunk_id"],
                    doc_id=rec["doc_id"],
                    text=rec["text"],
                    score=score,
                )
            )

        return sorted(scored, key=lambda x: x.score, reverse=True)[:top_k]
