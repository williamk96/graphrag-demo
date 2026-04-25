from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.app.models import Chunk, Document, Domain, GraphPolicyRecord, Memory
from backend.app.schemas import (
    DomainInsightOut,
    DomainOntologyOut,
    DomainStatsOut,
    MemoryCreateIn,
    MemoryOut,
    MemoryUpdateIn,
    StarterPromptOut,
)
from src.ontology import default_counter_uas_ontology, ontology_from_json, ontology_to_json


def ensure_domain_ontology(db: Session, domain: Domain) -> Domain:
    if domain.ontology_json:
        return domain
    ontology = default_counter_uas_ontology()
    domain.ontology_json = ontology_to_json(ontology)
    domain.ontology_version = ontology.version
    db.commit()
    db.refresh(domain)
    return domain


def get_domain_ontology(db: Session, domain_id: int) -> DomainOntologyOut:
    domain = _get_domain(db, domain_id)
    ensure_domain_ontology(db, domain)
    ontology = ontology_from_json(domain.ontology_json, fallback_name=domain.name)
    return DomainOntologyOut(domain_id=domain.id, ontology=ontology.model_dump())


def update_domain_ontology(db: Session, domain_id: int, ontology_payload: dict) -> DomainOntologyOut:
    domain = _get_domain(db, domain_id)
    current_version = domain.ontology_version or 1
    ontology_payload = dict(ontology_payload)
    ontology_payload["version"] = current_version + 1
    domain.ontology_json = ontology_to_json(ontology_payload)
    domain.ontology_version = current_version + 1
    db.commit()
    db.refresh(domain)
    return get_domain_ontology(db, domain.id)


def get_domain_stats(db: Session, domain_id: int) -> DomainStatsOut:
    _get_domain(db, domain_id)
    document_count = db.scalar(select(func.count(Document.id)).where(Document.domain_id == domain_id)) or 0
    policy_rows = list(db.scalars(select(GraphPolicyRecord).where(GraphPolicyRecord.domain_id == domain_id)))
    coverage_counts: dict[str, int] = {}
    quality_counts: dict[str, int] = {}
    for row in policy_rows:
        coverage_counts[row.coverage_mode] = coverage_counts.get(row.coverage_mode, 0) + 1
        if row.quality_action:
            quality_counts[row.quality_action] = quality_counts.get(row.quality_action, 0) + 1
    return DomainStatsOut(
        domain_id=domain_id,
        document_count=document_count,
        indexed_document_count=len(policy_rows),
        coverage_counts=coverage_counts,
        quality_counts=quality_counts,
    )


def starter_prompts(db: Session, domain_id: int) -> list[StarterPromptOut]:
    domain = _get_domain(db, domain_id)
    ontology = ontology_from_json(domain.ontology_json, fallback_name=domain.name)
    rows = list(
        db.execute(
            select(Document.title, GraphPolicyRecord.coverage_mode, GraphPolicyRecord.graph_disposition)
            .join(GraphPolicyRecord, GraphPolicyRecord.document_id == Document.id)
            .where(Document.domain_id == domain_id)
            .order_by(desc(GraphPolicyRecord.coverage_score))
            .limit(5)
        )
    )
    citation_titles = [row.title for row in rows[:3]]
    domain_name = domain.name
    priority = ontology.priority_terms[:3] or ["requirements", "capabilities", "gaps"]
    prompts = [
        (
            "Capability duplication",
            f"Which {priority[0]} efforts or requirements appear duplicative in {domain_name}?",
        ),
        (
            "Unresolved gaps",
            f"What unresolved capability gaps or shortfalls recur across {domain_name}?",
        ),
        (
            "Briefing prep",
            f"What should I review first before briefing leadership on {domain_name}?",
        ),
        (
            "Ownership",
            f"Which organizations, systems, or programs are most connected to the highest-priority issues?",
        ),
    ]
    return [
        StarterPromptOut(label=label, prompt=prompt, citation_doc_ids=citation_titles)
        for label, prompt in prompts
    ]


def domain_insights(db: Session, domain_id: int) -> list[DomainInsightOut]:
    _get_domain(db, domain_id)
    policy_rows = list(
        db.execute(
            select(Document.title, Document.id, GraphPolicyRecord.coverage_mode, GraphPolicyRecord.coverage_score, GraphPolicyRecord.graph_disposition)
            .join(GraphPolicyRecord, GraphPolicyRecord.document_id == Document.id)
            .where(GraphPolicyRecord.domain_id == domain_id)
            .order_by(desc(GraphPolicyRecord.coverage_score))
            .limit(8)
        )
    )
    chunks = list(
        db.execute(
            select(Document.title, Chunk.text)
            .join(Chunk, Chunk.document_id == Document.id)
            .where(Document.domain_id == domain_id)
            .limit(250)
        )
    )
    duplicate_docs = _docs_matching(chunks, ["duplicate", "duplicative", "redundant", "overlap"])
    gap_docs = _docs_matching(chunks, ["gap", "shortfall", "deficiency", "unresolved"])
    policy_docs = _docs_matching(chunks, ["supersede", "conflict", "authority", "responsible"])
    corrective_docs = _docs_matching(chunks, ["lesson learned", "corrective action", "recommendation", "recurring"])

    insights: list[DomainInsightOut] = []
    if duplicate_docs:
        insights.append(DomainInsightOut(kind="duplication", title="Possible overlapping requirements", detail="Documents contain duplicate, redundant, or overlapping capability language.", citation_doc_ids=duplicate_docs[:5]))
    if gap_docs:
        insights.append(DomainInsightOut(kind="gap", title="Recurring gap language", detail="Documents contain repeated gap, shortfall, deficiency, or unresolved-issue language.", citation_doc_ids=gap_docs[:5]))
    if policy_docs:
        insights.append(DomainInsightOut(kind="policy", title="Policy deconfliction candidates", detail="Documents contain authority, responsibility, conflict, or supersession language.", citation_doc_ids=policy_docs[:5]))
    if corrective_docs:
        insights.append(DomainInsightOut(kind="traceability", title="Lessons learned traceability candidates", detail="Documents contain corrective action, recommendation, or recurring lesson language.", citation_doc_ids=corrective_docs[:5]))
    if policy_rows:
        top_docs = [row.title for row in policy_rows[:5]]
        insights.append(DomainInsightOut(kind="coverage", title="Highest graph-value documents", detail="These documents scored highest under the coverage classifier.", citation_doc_ids=top_docs))
    return insights


def list_memories(db: Session, domain_id: int) -> list[MemoryOut]:
    _get_domain(db, domain_id)
    rows = list(
        db.scalars(
            select(Memory)
            .where(Memory.domain_id == domain_id)
            .order_by(Memory.enabled.desc(), desc(Memory.rank_score), desc(Memory.updated_at))
        )
    )
    return [_memory_out(row) for row in rows]


def create_memory(db: Session, domain_id: int, payload: MemoryCreateIn) -> MemoryOut:
    _get_domain(db, domain_id)
    memory = Memory(
        domain_id=domain_id,
        text=payload.text.strip(),
        rank_score=payload.rank_score,
        enabled=payload.enabled,
        source_conversation_id=payload.source_conversation_id,
        source_message_id=payload.source_message_id,
    )
    db.add(memory)
    db.commit()
    db.refresh(memory)
    return _memory_out(memory)


def update_memory(db: Session, memory_id: int, payload: MemoryUpdateIn) -> MemoryOut:
    memory = db.get(Memory, memory_id)
    if memory is None:
        raise ValueError(f"Memory {memory_id} not found")
    if payload.text is not None:
        memory.text = payload.text.strip()
    if payload.rank_score is not None:
        memory.rank_score = payload.rank_score
    if payload.enabled is not None:
        memory.enabled = payload.enabled
    memory.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(memory)
    return _memory_out(memory)


def delete_memory(db: Session, memory_id: int) -> None:
    memory = db.get(Memory, memory_id)
    if memory is None:
        raise ValueError(f"Memory {memory_id} not found")
    db.delete(memory)
    db.commit()


def ranked_memory_text(db: Session, domain_ids: list[int], *, approx_token_budget: int = 500) -> tuple[str, list[int]]:
    if not domain_ids or approx_token_budget <= 0:
        return "", []
    rows = list(
        db.scalars(
            select(Memory)
            .where(Memory.domain_id.in_(domain_ids), Memory.enabled.is_(True))
            .order_by(desc(Memory.rank_score), desc(Memory.updated_at))
            .limit(20)
        )
    )
    selected: list[str] = []
    selected_ids: list[int] = []
    used = 0
    for row in rows:
        approx = max(1, len(row.text) // 4)
        if selected and used + approx > approx_token_budget:
            break
        selected.append(f"- {row.text}")
        selected_ids.append(row.id)
        used += approx
    return "\n".join(selected), selected_ids


def propose_memory_from_interaction(db: Session, *, domain_ids: list[int], conversation_id: int, message_id: int, user_text: str) -> None:
    if not domain_ids:
        return
    compact = " ".join(user_text.split())
    if len(compact) < 40:
        return
    memory_text = f"User is interested in: {compact[:180]}"
    existing = db.scalar(select(Memory).where(Memory.domain_id == domain_ids[0], Memory.text == memory_text))
    if existing is not None:
        existing.rank_score = min(1.0, existing.rank_score + 0.05)
        existing.updated_at = datetime.now(timezone.utc)
        return
    db.add(
        Memory(
            domain_id=domain_ids[0],
            source_conversation_id=conversation_id,
            source_message_id=message_id,
            text=memory_text,
            rank_score=0.55,
            enabled=True,
        )
    )


def _docs_matching(rows: list, terms: list[str]) -> list[str]:
    docs: list[str] = []
    seen: set[str] = set()
    for title, text in rows:
        lowered = (text or "").lower()
        if not any(term in lowered for term in terms):
            continue
        if title in seen:
            continue
        seen.add(title)
        docs.append(title)
    return docs


def _memory_out(memory: Memory) -> MemoryOut:
    return MemoryOut(
        id=memory.id,
        domain_id=memory.domain_id,
        text=memory.text,
        rank_score=memory.rank_score,
        enabled=memory.enabled,
        source_conversation_id=memory.source_conversation_id,
        source_message_id=memory.source_message_id,
        created_at=memory.created_at,
        updated_at=memory.updated_at,
    )


def _get_domain(db: Session, domain_id: int) -> Domain:
    domain = db.get(Domain, domain_id)
    if domain is None:
        raise ValueError(f"Domain {domain_id} not found")
    return domain
