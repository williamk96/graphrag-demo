from __future__ import annotations

import re

from src.llm import chat_text
from src.models import GraphContext, QAResult, RetrievedChunk


SYSTEM_PROMPT = (
    "You are a grounded QA assistant. "
    "Respond in Markdown format. "
    "Use short sections, bullets, and emphasis when they improve clarity. "
    "Do not wrap the entire response in a code block. "
    "Base the answer only on the provided evidence and acknowledge uncertainty when the evidence is incomplete."
)


def _dedupe_chunks(chunks: list[RetrievedChunk], *, limit: int | None = None) -> list[RetrievedChunk]:
    deduped: list[RetrievedChunk] = []
    seen_chunk_ids: set[str] = set()
    for chunk in chunks:
        if chunk.chunk_id in seen_chunk_ids:
            continue
        deduped.append(chunk)
        seen_chunk_ids.add(chunk.chunk_id)
        if limit is not None and len(deduped) >= limit:
            break
    return deduped


def _doc_citations(chunks: list[RetrievedChunk]) -> list[str]:
    citations: list[str] = []
    seen_doc_ids: set[str] = set()
    for chunk in chunks:
        if chunk.doc_id in seen_doc_ids:
            continue
        citations.append(chunk.doc_id)
        seen_doc_ids.add(chunk.doc_id)
    return citations


def _chunk_citations(chunks: list[RetrievedChunk]) -> list[str]:
    return [chunk.chunk_id for chunk in _dedupe_chunks(chunks)]


def _rank_graph_edges(
    traversed_edges: list[dict],
    supporting_chunks: list[RetrievedChunk],
    *,
    limit: int = 6,
) -> list[dict]:
    supporting_chunk_ids = {chunk.chunk_id for chunk in supporting_chunks}
    ranked = sorted(
        traversed_edges,
        key=lambda edge: (
            0 if edge.get("chunk_id") in supporting_chunk_ids else 1,
            edge.get("source", ""),
            edge.get("target", ""),
            edge.get("rel_type", ""),
        ),
    )
    return ranked[:limit]


def _format_chunks(chunks: list[RetrievedChunk]) -> str:
    return "\n\n".join(f"[{chunk.doc_id}] {chunk.text}" for chunk in chunks)


def _format_graph_edges(traversed_edges: list[dict], supporting_chunks: list[RetrievedChunk]) -> str:
    supporting_chunk_ids = {chunk.chunk_id for chunk in supporting_chunks}
    lines: list[str] = []
    for edge in traversed_edges:
        chunk_id = edge.get("chunk_id") or "unknown"
        base = (
            f"{edge.get('source', '?')} | {edge.get('rel_type', '?')} | {edge.get('target', '?')}"
        )
        if chunk_id in supporting_chunk_ids:
            lines.append(base)
            continue
        evidence = (edge.get("evidence") or "").strip()
        if evidence:
            lines.append(f"{base} | evidence={evidence}")
        else:
            lines.append(base)
    return "\n".join(lines)


def _build_hybrid_chunks(
    graph_chunks: list[RetrievedChunk],
    vector_chunks: list[RetrievedChunk],
    *,
    graph_limit: int = 4,
    vector_limit: int = 3,
    total_limit: int = 6,
) -> list[RetrievedChunk]:
    packaged: list[RetrievedChunk] = []
    seen_chunk_ids: set[str] = set()

    for chunk in graph_chunks[:graph_limit]:
        if chunk.chunk_id in seen_chunk_ids:
            continue
        packaged.append(chunk)
        seen_chunk_ids.add(chunk.chunk_id)
        if len(packaged) >= total_limit:
            return packaged

    for chunk in vector_chunks[:vector_limit]:
        if chunk.chunk_id in seen_chunk_ids:
            continue
        packaged.append(chunk)
        seen_chunk_ids.add(chunk.chunk_id)
        if len(packaged) >= total_limit:
            return packaged

    return packaged


def _history_section(conversation_history: str | None) -> str:
    if not conversation_history:
        return ""
    return f"\nConversation History:\n{conversation_history}\n"


def _normalize_answer_text(answer: str) -> str:
    return re.sub(r"(?<!\s)(\[[A-Za-z0-9_.-]+\])(?!\()", r" \1", answer).strip()


def answer_with_vector(question: str, chunks: list[RetrievedChunk], *, conversation_history: str | None = None) -> QAResult:
    packaged_chunks = _dedupe_chunks(chunks, limit=5)
    context = _format_chunks(packaged_chunks)
    prompt = f'''
Answer the question using only the provided context.
Cite document IDs inline using bracketed references like [100033Ep].
Use the conversation history only as background for follow-up context; do not cite it as evidence.

Question:
{question}
{_history_section(conversation_history)}

Context:
{context}
'''
    answer = _normalize_answer_text(chat_text(SYSTEM_PROMPT, prompt))
    return QAResult(
        question=question,
        answer=answer,
        citations=_doc_citations(packaged_chunks),
        evidence_chunk_ids=_chunk_citations(packaged_chunks),
        route="vector",
    )


def answer_with_graph(question: str, graph_ctx: GraphContext, *, conversation_history: str | None = None) -> QAResult:
    packaged_chunks = _dedupe_chunks(graph_ctx.supporting_chunks, limit=4)
    ranked_edges = _rank_graph_edges(graph_ctx.traversed_edges, packaged_chunks, limit=6)
    entities = ", ".join(graph_ctx.matched_entities) or "None"
    edges = _format_graph_edges(ranked_edges, packaged_chunks)
    chunks = _format_chunks(packaged_chunks)

    prompt = f'''
Answer the question using the graph context and supporting chunks.
Prefer relationship-aware reasoning.
Cite document IDs inline using bracketed references like [100033Ep].
Use the conversation history only as background for follow-up context; do not cite it as evidence.

Question:
{question}
{_history_section(conversation_history)}

Matched Entities:
{entities}

Subgraph Summary:
{edges}

Supporting Chunks:
{chunks}
'''
    answer = _normalize_answer_text(chat_text(SYSTEM_PROMPT, prompt))
    return QAResult(
        question=question,
        answer=answer,
        citations=_doc_citations(packaged_chunks),
        evidence_chunk_ids=_chunk_citations(packaged_chunks),
        route="graph",
    )


def answer_with_hybrid(
    question: str,
    graph_ctx: GraphContext,
    vector_chunks: list[RetrievedChunk],
    *,
    conversation_history: str | None = None,
) -> QAResult:
    packaged_chunks = _build_hybrid_chunks(graph_ctx.supporting_chunks, vector_chunks)
    ranked_edges = _rank_graph_edges(graph_ctx.traversed_edges, packaged_chunks, limit=6)
    entities = ", ".join(graph_ctx.matched_entities) or "None"
    edges = _format_graph_edges(ranked_edges, packaged_chunks)
    compact_context = _format_chunks(packaged_chunks)

    prompt = f'''
Answer the question using both graph retrieval evidence and vector retrieval evidence.
Prefer graph relationships for multi-hop reasoning and vector chunks for direct textual grounding.
If the two sources disagree, explain the uncertainty briefly.
Cite document IDs inline using bracketed references like [100033Ep].
Use the conversation history only as background for follow-up context; do not cite it as evidence.

Question:
{question}
{_history_section(conversation_history)}

Matched Graph Entities:
{entities}

Graph Relationships:
{edges}

Evidence Chunks:
{compact_context}
'''
    answer = _normalize_answer_text(chat_text(SYSTEM_PROMPT, prompt))
    return QAResult(
        question=question,
        answer=answer,
        citations=_doc_citations(packaged_chunks),
        evidence_chunk_ids=_chunk_citations(packaged_chunks),
        route="hybrid",
    )
