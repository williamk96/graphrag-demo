from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    foundry_url: str
    foundry_pat: str
    neo4j_uri: str
    neo4j_username: str
    neo4j_password: str
    embedding_model: str = "text-embedding-3-small"
    chat_model: str = "gpt-5"
    foundry_verify_ssl: bool = True
    foundry_cert_file: str | None = None
    chunk_size: int = 2400
    chunk_overlap: int = 250
    graph_extract_workers: int = 4
    graph_write_workers: int = 2
    graph_queue_size: int = 32
    graph_ai_enrichment_enabled: bool = False
    graph_ai_enrichment_max_chunks: int = 25
    vector_top_k: int = 5
    graph_hops: int = 2


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default

    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean-like value, got {raw!r}")


def _validate_provider(provider: str) -> str:
    normalized = provider.strip().lower()
    if normalized != "foundry":
        raise ValueError(
            f"Unsupported LLM_PROVIDER {provider!r}. Only 'foundry' is implemented in this project."
        )
    return normalized


def _resolve_cert_file(path_value: str | None) -> str | None:
    if not path_value:
        return None

    cert_path = Path(path_value).expanduser()
    if not cert_path.is_file():
        raise FileNotFoundError(
            f"FOUNDRY_CERT_FILE points to a missing or unreadable file: {cert_path}"
        )
    return str(cert_path)


def get_settings() -> Settings:
    verify_ssl = _parse_bool_env("FOUNDRY_VERIFY_SSL", True)
    cert_file = _resolve_cert_file(os.getenv("FOUNDRY_CERT_FILE"))

    return Settings(
        llm_provider=_validate_provider(os.getenv("LLM_PROVIDER", "foundry")),
        foundry_url=os.environ["FOUNDRY_URL"].rstrip("/"),
        foundry_pat=os.environ["FOUNDRY_PAT"],
        neo4j_uri=os.environ["NEO4J_URI"],
        neo4j_username=os.environ["NEO4J_USERNAME"],
        neo4j_password=os.environ["NEO4J_PASSWORD"],
        embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        chat_model=os.getenv("CHAT_MODEL", "gpt-5"),
        foundry_verify_ssl=verify_ssl,
        foundry_cert_file=cert_file,
        chunk_size=int(os.getenv("CHUNK_SIZE", "2400")),
        chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "250")),
        graph_extract_workers=int(os.getenv("GRAPH_EXTRACT_WORKERS", "4")),
        graph_write_workers=int(os.getenv("GRAPH_WRITE_WORKERS", "2")),
        graph_queue_size=int(os.getenv("GRAPH_QUEUE_SIZE", "32")),
        graph_ai_enrichment_enabled=_parse_bool_env("GRAPH_AI_ENRICHMENT_ENABLED", False),
        graph_ai_enrichment_max_chunks=int(os.getenv("GRAPH_AI_ENRICHMENT_MAX_CHUNKS", "25")),
    )
