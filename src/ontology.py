from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


DEFAULT_RELATIONSHIP_TYPES = [
    "RELATES_TO",
    "DEPENDS_ON",
    "OWNED_BY",
    "AFFECTS",
    "PART_OF",
    "REPORTED_IN",
    "MITIGATES",
    "DUPLICATES",
    "GAPS",
    "FUNDED_BY",
    "ALIGNED_TO",
    "SUPERSEDES",
    "IMPLEMENTS",
    "CONFLICTS_WITH",
    "ASSIGNS_RESPONSIBILITY_TO",
    "RECOMMENDS",
    "CORRECTIVE_ACTION_FOR",
    "OWNED_ACTION_BY",
    "RECURS_WITH",
]


@dataclass(frozen=True)
class DomainOntology:
    name: str
    version: int = 1
    entity_types: list[str] = field(default_factory=list)
    relationship_types: list[str] = field(default_factory=list)
    synonyms: dict[str, list[str]] = field(default_factory=dict)
    cue_phrases: dict[str, list[str]] = field(default_factory=dict)
    priority_terms: list[str] = field(default_factory=list)
    forbidden_relationships: list[str] = field(default_factory=list)
    enrichment_rules: dict[str, Any] = field(default_factory=dict)

    def model_dump(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "entity_types": self.entity_types,
            "relationship_types": self.relationship_types,
            "synonyms": self.synonyms,
            "cue_phrases": self.cue_phrases,
            "priority_terms": self.priority_terms,
            "forbidden_relationships": self.forbidden_relationships,
            "enrichment_rules": self.enrichment_rules,
        }


def default_counter_uas_ontology() -> DomainOntology:
    return DomainOntology(
        name="Counter-UAS Requirements Intelligence",
        entity_types=[
            "Capability",
            "Requirement",
            "Threat",
            "System",
            "Program",
            "Unit",
            "Mission",
            "Gap",
            "Sensor",
            "Effector",
            "Location",
            "FundingLine",
            "Organization",
            "Policy",
            "CorrectiveAction",
        ],
        relationship_types=DEFAULT_RELATIONSHIP_TYPES,
        synonyms={
            "Counter-UAS": ["C-UAS", "CUAS", "counter unmanned aircraft", "counter drone"],
            "Unmanned Aircraft System": ["UAS", "UAV", "drone", "small UAS", "sUAS"],
            "Capability Gap": ["gap", "shortfall", "deficiency", "unmet need"],
        },
        cue_phrases={
            "MITIGATES": ["mitigates", "addresses", "counters", "defeats", "protects against"],
            "DUPLICATES": ["duplicates", "overlaps", "redundant with", "similar to"],
            "DEPENDS_ON": ["depends on", "requires", "enabled by", "contingent on"],
            "GAPS": ["gap", "shortfall", "deficiency", "unmet requirement"],
            "OWNED_BY": ["owned by", "sponsored by", "managed by", "responsible for"],
            "FUNDED_BY": ["funded by", "appropriated by", "resourced by"],
            "IMPLEMENTS": ["implements", "executes", "supports implementation of"],
            "SUPERSEDES": ["supersedes", "replaces", "cancels"],
            "CONFLICTS_WITH": ["conflicts with", "inconsistent with", "contradicts"],
            "RECOMMENDS": ["recommends", "recommended", "proposes"],
            "CORRECTIVE_ACTION_FOR": ["corrective action", "remediation for", "fixes"],
            "RECURS_WITH": ["recurs", "repeated", "again identified", "persistent"],
        },
        priority_terms=[
            "counter-uas",
            "cuas",
            "uas",
            "drone",
            "capability gap",
            "requirement",
            "mitigation",
            "redundant",
            "corrective action",
            "supersedes",
        ],
        enrichment_rules={
            "ai_enrichment_budget_chunks": 25,
            "force_light_graph_priority_score": 0.8,
        },
    )


def ontology_from_json(value: str | None, *, fallback_name: str = "Default") -> DomainOntology:
    if not value:
        return default_counter_uas_ontology()
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return default_counter_uas_ontology()
    base = default_counter_uas_ontology().model_dump()
    base.update({key: item for key, item in data.items() if item is not None})
    base["name"] = base.get("name") or fallback_name
    base["version"] = int(base.get("version") or 1)
    return DomainOntology(**base)


def ontology_to_json(ontology: DomainOntology | dict[str, Any]) -> str:
    if isinstance(ontology, DomainOntology):
        payload = ontology.model_dump()
    else:
        payload = ontology
    return json.dumps(payload, indent=2, sort_keys=True)
