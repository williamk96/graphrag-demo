from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.models import Conversation, ConversationDomainScope, Document, Message
from backend.app.schemas import (
    ChatCitationOut,
    ChatMessageEntryOut,
    ChatMessageIn,
    ChatMessageOut,
    ConversationDetailOut,
    ConversationListItemOut,
)
from backend.app.services.retrieval import retrieve_graph_context, retrieve_vector_chunks
from backend.app.services.domain_intelligence import propose_memory_from_interaction, ranked_memory_text
from backend.app.tasks import generate_conversation_title
from src.answer import answer_with_hybrid, answer_with_vector
from src.models import GraphContext, RetrievedChunk


TITLE_FALLBACK_LENGTH = 48
MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_APPROX_TOKENS = 2500
MAX_MEMORY_APPROX_TOKENS = 500


@dataclass
class DomainScopedChatContext:
    allowed_doc_ids: set[str]
    citation_lookup: dict[str, Document]


def _normalize_scope(payload: ChatMessageIn) -> list[int]:
    return payload.scoped_domain_ids or ([payload.domain_id] if payload.domain_id else [])


def _fallback_title(content: str) -> str:
    compact = " ".join(content.split())
    if not compact:
        return "New Conversation"
    return compact[:TITLE_FALLBACK_LENGTH].rstrip() or "New Conversation"


def _serialize_citations(citations: list[ChatCitationOut]) -> str:
    return json.dumps([citation.model_dump() for citation in citations])


def _deserialize_citations(value: str | None) -> list[ChatCitationOut]:
    if not value:
        return []
    try:
        return [ChatCitationOut(**item) for item in json.loads(value)]
    except Exception:
        return []


def _message_preview(message: Message | None) -> str:
    if message is None or not message.content.strip():
        return "No messages yet."
    compact = " ".join(message.content.split())
    return compact[:120] + ("..." if len(compact) > 120 else "")


def _build_domain_context(db: Session, scoped_domain_ids: list[int]) -> DomainScopedChatContext:
    stmt = select(Document)
    if scoped_domain_ids:
        stmt = stmt.where(Document.domain_id.in_(scoped_domain_ids))
    documents = list(db.scalars(stmt))
    citation_lookup = {
        document.title: document
        for document in documents
    }
    return DomainScopedChatContext(
        allowed_doc_ids=set(citation_lookup),
        citation_lookup=citation_lookup,
    )


def _filter_vector_chunks(chunks: list[RetrievedChunk], allowed_doc_ids: set[str]) -> list[RetrievedChunk]:
    if not allowed_doc_ids:
        return []
    return [chunk for chunk in chunks if chunk.doc_id in allowed_doc_ids]


def _filter_graph_context(graph_ctx: GraphContext, allowed_doc_ids: set[str]) -> GraphContext:
    if not allowed_doc_ids:
        return GraphContext(matched_entities=graph_ctx.matched_entities, traversed_edges=[], supporting_chunks=[])

    filtered_chunks = [chunk for chunk in graph_ctx.supporting_chunks if chunk.doc_id in allowed_doc_ids]
    filtered_edges = [
        edge
        for edge in graph_ctx.traversed_edges
        if not edge.get("doc_id") or edge.get("doc_id") in allowed_doc_ids
    ]

    return GraphContext(
        matched_entities=graph_ctx.matched_entities,
        traversed_edges=filtered_edges,
        supporting_chunks=filtered_chunks,
    )


def _history_window(messages: list[Message]) -> list[Message]:
    selected: list[Message] = []
    approx_tokens = 0
    for message in reversed(messages):
        content = message.content.strip()
        if not content:
            continue
        message_tokens = max(1, len(content) // 4)
        if selected and (len(selected) >= MAX_HISTORY_MESSAGES or approx_tokens + message_tokens > MAX_HISTORY_APPROX_TOKENS):
            break
        selected.append(message)
        approx_tokens += message_tokens
    return list(reversed(selected))


def _format_history(messages: list[Message]) -> str:
    if not messages:
        return ""
    return "\n".join(f"{message.role.title()}: {message.content}" for message in messages)


def _context_with_memories(history_text: str, memory_text: str) -> str:
    if not memory_text:
        return history_text
    if not history_text:
        return f"Relevant User Memories:\n{memory_text}"
    return f"Relevant User Memories:\n{memory_text}\n\nConversation:\n{history_text}"


def _extract_inline_doc_ids(text: str) -> list[str]:
    seen: set[str] = set()
    doc_ids: list[str] = []
    for match in re.finditer(r"\[([A-Za-z0-9_.-]+)\](?!\()", text):
        doc_id = match.group(1)
        if doc_id in seen:
            continue
        seen.add(doc_id)
        doc_ids.append(doc_id)
    return doc_ids


def _messages_for_conversation(
    db: Session,
    conversation_id: int,
    *,
    limit: int = 25,
) -> list[Message]:
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    )
    messages = list(db.scalars(stmt))
    messages.reverse()
    return messages


def _conversation_to_detail(db: Session, conversation: Conversation, *, limit: int = 25) -> ConversationDetailOut:
    messages = _messages_for_conversation(db, conversation.id, limit=limit)
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        title_status=conversation.title_status,
        default_domain_id=conversation.default_domain_id,
        scope_mode=conversation.scope_mode,
        messages=[
            ChatMessageEntryOut(
                id=message.id,
                role=message.role,
                content=message.content,
                citations=_deserialize_citations(message.citations_json),
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


def _ensure_conversation(db: Session, payload: ChatMessageIn) -> tuple[Conversation, bool]:
    if payload.conversation_id is not None:
        conversation = db.get(Conversation, payload.conversation_id)
        if conversation is not None:
            return conversation, False

    fallback_title = _fallback_title(payload.content)
    conversation = Conversation(
        default_domain_id=payload.domain_id,
        title=fallback_title,
        title_status="pending",
        scope_mode=payload.scope_mode,
    )
    db.add(conversation)
    db.flush()

    scoped_domain_ids = _normalize_scope(payload)
    for domain_id in scoped_domain_ids:
        db.add(ConversationDomainScope(conversation_id=conversation.id, domain_id=domain_id))

    db.commit()
    db.refresh(conversation)
    return conversation, True


def list_conversations(db: Session, domain_id: int | None) -> list[ConversationListItemOut]:
    conversations = list(db.scalars(select(Conversation).order_by(desc(Conversation.updated_at))))
    if domain_id is not None:
        conversations = [
            conversation
            for conversation in conversations
            if conversation.default_domain_id == domain_id
            or any(scope.domain_id == domain_id for scope in conversation.scoped_domains)
        ]

    items: list[ConversationListItemOut] = []
    for conversation in conversations:
        last_message = db.scalar(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(1)
        )
        items.append(
            ConversationListItemOut(
                id=conversation.id,
                title=conversation.title,
                title_status=conversation.title_status,
                default_domain_id=conversation.default_domain_id,
                scope_mode=conversation.scope_mode,
                last_message_preview=_message_preview(last_message),
                updated_at=conversation.updated_at,
            )
        )
    return items


def get_conversation_detail(db: Session, conversation_id: int, *, limit: int = 25) -> ConversationDetailOut:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise ValueError(f"Conversation {conversation_id} not found")
    return _conversation_to_detail(db, conversation, limit=limit)


def rename_conversation(db: Session, conversation_id: int, title: str) -> ConversationDetailOut:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise ValueError(f"Conversation {conversation_id} not found")
    conversation.title = title.strip()
    conversation.title_status = "ready"
    db.commit()
    db.refresh(conversation)
    return _conversation_to_detail(db, conversation)


def create_chat_response(db: Session, payload: ChatMessageIn) -> ChatMessageOut:
    conversation, created = _ensure_conversation(db, payload)
    scoped_domain_ids = _normalize_scope(payload)

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=payload.content,
        retrieval_mode=payload.retrieval_mode,
        effective_domain_scope=json.dumps(scoped_domain_ids),
    )
    db.add(user_message)
    db.flush()

    recent_messages = _messages_for_conversation(db, conversation.id, limit=30)
    history_messages = _history_window(recent_messages[:-1])
    history_text = _format_history(history_messages)
    memory_text, memory_ids = ranked_memory_text(db, scoped_domain_ids, approx_token_budget=MAX_MEMORY_APPROX_TOKENS)
    prompt_history_text = _context_with_memories(history_text, memory_text)

    route = "unavailable"
    cited_doc_ids: list[str] = []
    evidence_chunk_ids: list[str] = []
    answer_text = "Retrieval backend is not yet available for the requested domain scope."
    citations: list[ChatCitationOut] = []

    domain_context = _build_domain_context(db, scoped_domain_ids)

    try:
        vector_chunks = _filter_vector_chunks(
            retrieve_vector_chunks(db, payload.content, domain_ids=scoped_domain_ids, top_k=8),
            domain_context.allowed_doc_ids,
        )
        filtered_graph_ctx = GraphContext(matched_entities=[], traversed_edges=[], supporting_chunks=[])
        if payload.retrieval_mode.value == "vector":
            answer = answer_with_vector(payload.content, vector_chunks, conversation_history=prompt_history_text)
        else:
            graph_ctx = retrieve_graph_context(payload.content, domain_ids=scoped_domain_ids, hops=2)
            filtered_graph_ctx = _filter_graph_context(graph_ctx, domain_context.allowed_doc_ids)
            answer = answer_with_hybrid(payload.content, filtered_graph_ctx, vector_chunks, conversation_history=prompt_history_text)

        has_evidence = bool(vector_chunks or filtered_graph_ctx.supporting_chunks)
        if not has_evidence:
            answer_text = "No grounded evidence was found in the selected domain scope for this question."
            route = "unavailable"
            citations = []
            cited_doc_ids = []
            evidence_chunk_ids = []
        else:
            route = answer.route or "unavailable"
            inline_doc_ids = _extract_inline_doc_ids(answer.answer)
            preferred_doc_ids = inline_doc_ids or answer.citations
            cited_doc_ids = [doc_id for doc_id in preferred_doc_ids if doc_id in domain_context.allowed_doc_ids]
            evidence_chunk_ids = answer.evidence_chunk_ids
            answer_text = answer.answer
            citations = [
                ChatCitationOut(
                    doc_id=doc_id,
                    title=domain_context.citation_lookup[doc_id].title,
                    filename=domain_context.citation_lookup[doc_id].filename,
                    document_id=domain_context.citation_lookup[doc_id].id,
                )
                for doc_id in cited_doc_ids
            ]
    except Exception as exc:
        answer_text = f"Retrieval unavailable: {exc}"

    db.add(
        Message(
            conversation_id=conversation.id,
            role="assistant",
            content=answer_text,
            citations_json=_serialize_citations(citations),
            retrieval_mode=payload.retrieval_mode,
            effective_domain_scope=json.dumps(scoped_domain_ids),
        )
    )
    propose_memory_from_interaction(
        db,
        domain_ids=scoped_domain_ids,
        conversation_id=conversation.id,
        message_id=user_message.id,
        user_text=payload.content,
    )
    conversation.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(conversation)

    if created:
        generate_conversation_title.send(conversation.id, payload.content)

    return ChatMessageOut(
        conversation_id=conversation.id,
        conversation_title=conversation.title,
        title_status=conversation.title_status,
        answer_text=answer_text,
        cited_doc_ids=cited_doc_ids,
        evidence_chunk_ids=evidence_chunk_ids,
        route=route,  # type: ignore[arg-type]
        effective_domain_scope=scoped_domain_ids,
        citations=citations,
        memory_ids=memory_ids,
    )
