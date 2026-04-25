from __future__ import annotations

from src.vector_store import LocalVectorStore
from src.models import RetrievedChunk
from src.paths import VECTOR_STORE_PATH


class VectorRetriever:
    def __init__(self, store_path: str = str(VECTOR_STORE_PATH)) -> None:
        self.store = LocalVectorStore(store_path)
        self.store.load()

    def retrieve(self, question: str, top_k: int = 5) -> list[RetrievedChunk]:
        return self.store.search(question, top_k=top_k)
