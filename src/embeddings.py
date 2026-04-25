from __future__ import annotations

from src.config import get_settings
from src.openai_client import EmbeddingsResult, build_inference_client

_settings = get_settings()
_client = build_inference_client()


def embed_texts(texts: list[str]) -> list[list[float]]:
    return embed_texts_with_usage(texts).vectors


def embed_texts_with_usage(texts: list[str]) -> EmbeddingsResult:
    return _client.embeddings(
        model=_settings.embedding_model,
        input_texts=texts,
    )
