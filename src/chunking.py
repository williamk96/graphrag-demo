from __future__ import annotations

from src.models import Chunk
from src.utils import build_chunk_id


def chunk_text(doc_id: str, text: str, chunk_size: int = 2400, overlap: int = 250) -> list[Chunk]:
    text = text.strip()
    chunks: list[Chunk] = []

    if not text:
        return chunks

    sections = [section.strip() for section in text.split("\n\n") if section.strip()]
    if len(sections) > 1:
        return _chunk_sections(doc_id, sections, chunk_size=chunk_size, overlap=overlap)

    start = 0
    idx = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        chunk_text_value = text[start:end]
        chunk_id = build_chunk_id(doc_id, idx, chunk_text_value[:80])
        chunks.append(
            Chunk(
                chunk_id=chunk_id,
                doc_id=doc_id,
                text=chunk_text_value,
                chunk_index=idx,
            )
        )
        if end == len(text):
            break
        start = end - overlap
        idx += 1

    return chunks


def _chunk_sections(doc_id: str, sections: list[str], *, chunk_size: int, overlap: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    buffer: list[str] = []
    buffer_len = 0

    def flush() -> None:
        nonlocal buffer, buffer_len
        if not buffer:
            return
        value = "\n\n".join(buffer).strip()
        chunk_id = build_chunk_id(doc_id, len(chunks), value[:80])
        chunks.append(Chunk(chunk_id=chunk_id, doc_id=doc_id, text=value, chunk_index=len(chunks)))
        if overlap > 0 and len(value) > overlap:
            buffer = [value[-overlap:]]
            buffer_len = len(buffer[0])
        else:
            buffer = []
            buffer_len = 0

    for section in sections:
        if len(section) > chunk_size:
            flush()
            start = 0
            while start < len(section):
                end = min(len(section), start + chunk_size)
                value = section[start:end]
                chunk_id = build_chunk_id(doc_id, len(chunks), value[:80])
                chunks.append(Chunk(chunk_id=chunk_id, doc_id=doc_id, text=value, chunk_index=len(chunks)))
                if end == len(section):
                    break
                start = end - overlap
            continue
        if buffer and buffer_len + len(section) + 2 > chunk_size:
            flush()
        buffer.append(section)
        buffer_len += len(section) + 2

    flush()
    return chunks
