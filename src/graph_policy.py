from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass

from src.canonicalize import canonicalize_entity
from src.models import Chunk
from src.ontology import DomainOntology


CoverageMode = str
QualityAction = str


@dataclass(frozen=True)
class CoverageDecision:
    mode: CoverageMode
    score: float
    features: dict[str, float | int]


@dataclass(frozen=True)
class QualityDecision:
    action: QualityAction
    score: float
    features: dict[str, float | int]


@dataclass(frozen=True)
class FastGraphResult:
    entities: list[dict[str, str]]
    relationships: list[dict[str, str]]
    elapsed_seconds: float


ENTITY_PATTERN = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9&/.-]{2,}(?:\s+[A-Z][A-Za-z0-9&/.-]{2,}){0,5}|[A-Z]{2,}(?:-[A-Z0-9]+)?)\b"
)


def _approx_tokens(text: str) -> int:
    return max(1, len(text.split()))


def _unique_terms(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        normalized = canonicalize_entity(value)
        if not normalized or normalized.lower() in seen:
            continue
        seen.add(normalized.lower())
        output.append(normalized)
    return output


def _ontology_terms(ontology: DomainOntology) -> list[str]:
    values: list[str] = []
    for key, aliases in ontology.synonyms.items():
        values.append(key)
        values.extend(aliases)
    values.extend(ontology.priority_terms)
    return _unique_terms(values)


def extract_fast_entities(text: str, ontology: DomainOntology, *, limit: int = 200) -> list[str]:
    candidates = ENTITY_PATTERN.findall(text)
    lowered = text.lower()
    for term in _ontology_terms(ontology):
        if term.lower() in lowered:
            candidates.append(term)
    ranked = Counter(_unique_terms(candidates))
    return [name for name, _count in ranked.most_common(limit)]


def _relation_cue_hits(text: str, ontology: DomainOntology) -> dict[str, int]:
    lowered = text.lower()
    hits: dict[str, int] = {}
    for rel_type, phrases in ontology.cue_phrases.items():
        count = 0
        for phrase in phrases:
            count += lowered.count(phrase.lower())
        if count:
            hits[rel_type] = count
    return hits


def classify_coverage(
    *,
    text: str,
    chunks: list[Chunk],
    ontology: DomainOntology,
    document_priority: float = 0.5,
    query_frequency: float = 0.0,
) -> CoverageDecision:
    token_count = _approx_tokens(text)
    chunk_count = len(chunks)
    entities = extract_fast_entities(text, ontology)
    entity_mentions = max(1, len(ENTITY_PATTERN.findall(text)) + len(_ontology_terms(ontology)))
    relation_hits = _relation_cue_hits(text, ontology)
    multi_entity_chunks = sum(1 for chunk in chunks if len(extract_fast_entities(chunk.text, ontology, limit=20)) >= 2)

    entity_density = len(entities) / max(1, token_count / 1000)
    unique_entity_ratio = min(1.0, len(entities) / entity_mentions)
    multi_entity_chunk_ratio = multi_entity_chunks / max(1, chunk_count)
    relation_cue_density = sum(relation_hits.values()) / max(1, token_count / 1000)

    size_score = min(1.0, token_count / 50000)
    entity_density_score = min(1.0, entity_density / 20)
    relation_cue_score = min(1.0, relation_cue_density / 12)
    priority_score = max(0.0, min(1.0, document_priority))
    query_frequency_score = max(0.0, min(1.0, query_frequency))

    score = (
        0.10 * size_score
        + 0.20 * entity_density_score
        + 0.15 * unique_entity_ratio
        + 0.15 * multi_entity_chunk_ratio
        + 0.15 * relation_cue_score
        + 0.15 * priority_score
        + 0.10 * query_frequency_score
    )

    if entity_density < 0.5 and relation_cue_density < 0.5:
        mode = "skip"
    elif token_count > 250000:
        mode = "entity_only"
    elif priority_score >= 0.8 and score < 0.50:
        mode = "light_graph"
    elif score < 0.25:
        mode = "skip"
    elif score < 0.50:
        mode = "entity_only"
    elif score < 0.75:
        mode = "light_graph"
    else:
        mode = "full_graph"

    return CoverageDecision(
        mode=mode,
        score=round(score, 4),
        features={
            "token_count": token_count,
            "chunk_count": chunk_count,
            "entity_density": round(entity_density, 4),
            "unique_entity_ratio": round(unique_entity_ratio, 4),
            "multi_entity_chunk_ratio": round(multi_entity_chunk_ratio, 4),
            "relation_cue_density": round(relation_cue_density, 4),
            "document_priority": round(priority_score, 4),
            "query_frequency": round(query_frequency_score, 4),
        },
    )


def extract_fast_graph(chunks: list[Chunk], ontology: DomainOntology, *, mode: CoverageMode) -> FastGraphResult:
    start = time.perf_counter()
    entity_rows: dict[str, dict[str, str]] = {}
    relationships: list[dict[str, str]] = []

    if mode == "skip":
        return FastGraphResult(entities=[], relationships=[], elapsed_seconds=0.0)

    allowed_relationships = set(ontology.relationship_types) - set(ontology.forbidden_relationships)
    cue_map = ontology.cue_phrases
    default_entity_type = ontology.entity_types[0] if ontology.entity_types else "Other"

    for chunk in chunks:
        names = extract_fast_entities(chunk.text, ontology, limit=40)
        for name in names:
            entity_rows[name] = {
                "canonical_name": name,
                "entity_type": _guess_entity_type(name, ontology, default_entity_type),
            }

        if mode == "entity_only" or len(names) < 2:
            continue

        lowered = chunk.text.lower()
        for rel_type, phrases in cue_map.items():
            if rel_type not in allowed_relationships:
                continue
            if not any(phrase.lower() in lowered for phrase in phrases):
                continue
            relationships.append(
                {
                    "source": names[0],
                    "target": names[1],
                    "rel_type": rel_type,
                    "evidence": _short_evidence(chunk.text, phrases),
                    "chunk_id": chunk.chunk_id,
                }
            )
            if mode == "light_graph":
                break

        if mode == "full_graph" and len(names) >= 3:
            relationships.append(
                {
                    "source": names[0],
                    "target": names[2],
                    "rel_type": "RELATES_TO",
                    "evidence": _short_evidence(chunk.text, ["related", "requirement", "capability"]),
                    "chunk_id": chunk.chunk_id,
                }
            )

    return FastGraphResult(
        entities=list(entity_rows.values()),
        relationships=_dedupe_relationships(relationships),
        elapsed_seconds=time.perf_counter() - start,
    )


def evaluate_quality(
    *,
    coverage_mode: CoverageMode,
    entities: list[dict[str, str]],
    relationships: list[dict[str, str]],
    token_count: int,
    retrieval_lift_score: float = 0.5,
) -> QualityDecision:
    if coverage_mode == "skip":
        return QualityDecision(action="accept", score=1.0, features={})

    edge_count = len(relationships)
    evidence_count = sum(1 for rel in relationships if rel.get("evidence"))
    edge_evidence_ratio = evidence_count / max(1, edge_count)
    canonicalization_stability = sum(1 for entity in entities if entity.get("canonical_name")) / max(1, len(entities))
    duplicate_edge_ratio = _duplicate_edge_ratio(relationships)
    weak_edge_ratio = sum(1 for rel in relationships if rel.get("rel_type") == "RELATES_TO") / max(1, edge_count)
    graph_density_score = min(1.0, edge_count / max(1, token_count / 1000))
    retrieval_lift = max(0.0, min(1.0, retrieval_lift_score))

    duplicate_penalty_score = 1 - duplicate_edge_ratio
    weak_edge_penalty_score = 1 - weak_edge_ratio
    score = (
        0.25 * edge_evidence_ratio
        + 0.20 * canonicalization_stability
        + 0.15 * duplicate_penalty_score
        + 0.15 * weak_edge_penalty_score
        + 0.10 * graph_density_score
        + 0.15 * retrieval_lift
    )

    if score >= 0.75:
        action = "accept"
    elif score >= 0.55:
        action = "degrade"
    elif score >= 0.35:
        action = "retry"
    else:
        action = "degrade"

    return QualityDecision(
        action=action,
        score=round(score, 4),
        features={
            "edge_evidence_ratio": round(edge_evidence_ratio, 4),
            "canonicalization_stability": round(canonicalization_stability, 4),
            "duplicate_edge_ratio": round(duplicate_edge_ratio, 4),
            "weak_edge_ratio": round(weak_edge_ratio, 4),
            "graph_density_score": round(graph_density_score, 4),
            "retrieval_lift_score": round(retrieval_lift, 4),
        },
    )


def _guess_entity_type(name: str, ontology: DomainOntology, default: str) -> str:
    lowered = name.lower()
    if any(term in lowered for term in ["gap", "shortfall", "deficiency"]):
        return "Gap" if "Gap" in ontology.entity_types else default
    if any(term in lowered for term in ["requirement", "shall", "must"]):
        return "Requirement" if "Requirement" in ontology.entity_types else default
    if any(term in lowered for term in ["policy", "instruction", "directive", "sop"]):
        return "Policy" if "Policy" in ontology.entity_types else default
    if any(term in lowered for term in ["program", "system", "sensor", "radar"]):
        return "System" if "System" in ontology.entity_types else default
    return default


def _short_evidence(text: str, phrases: list[str]) -> str:
    compact = " ".join(text.split())
    lowered = compact.lower()
    for phrase in phrases:
        index = lowered.find(phrase.lower())
        if index >= 0:
            start = max(0, index - 80)
            end = min(len(compact), index + len(phrase) + 120)
            return compact[start:end]
    return compact[:220]


def _dedupe_relationships(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    output: list[dict[str, str]] = []
    for row in rows:
        key = (row["source"], row["rel_type"], row["target"])
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def _duplicate_edge_ratio(rows: list[dict[str, str]]) -> float:
    if not rows:
        return 0.0
    keys = [(row.get("source", ""), row.get("rel_type", ""), row.get("target", "")) for row in rows]
    return 1 - (len(set(keys)) / len(keys))
