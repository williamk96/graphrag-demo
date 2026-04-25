from __future__ import annotations

import hashlib
import json
from pathlib import Path
from dataclasses import dataclass

from src.paths import RAW_PDF_DIR

def stable_id(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_doc_id(path: Path) -> str:
    return path.stem


def build_chunk_id(doc_id: str, chunk_index: int, chunk_text_preview: str) -> str:
    return stable_id(f"{doc_id}:{chunk_index}:{chunk_text_preview}")


def load_text_files(folder: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for path in sorted(Path(folder).glob("*.txt")):
        items.append((build_doc_id(path), path.read_text(encoding="utf-8")))
    return items


def read_json_file(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_file(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.tmp")
    temp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temp_path.replace(path)


@dataclass(frozen=True)
class SourceDocument:
    doc_id: str
    filename: str
    path: Path


def list_source_documents(folder: Path = RAW_PDF_DIR) -> list[SourceDocument]:
    return [
        SourceDocument(doc_id=path.stem, filename=path.name, path=path)
        for path in sorted(folder.glob("*.pdf"))
    ]


def build_source_document_index(folder: Path = RAW_PDF_DIR) -> dict[str, SourceDocument]:
    return {document.doc_id: document for document in list_source_documents(folder)}
