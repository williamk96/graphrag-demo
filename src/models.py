from __future__ import annotations

from pydantic import BaseModel, Field
from typing import List, Optional


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    text: str
    chunk_index: int


class Entity(BaseModel):
    name: str
    entity_type: str
    aliases: List[str] = Field(default_factory=list)


class Relationship(BaseModel):
    source: str
    target: str
    rel_type: str
    evidence: str


class ExtractionResult(BaseModel):
    entities: List[Entity]
    relationships: List[Relationship]


class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    text: str
    score: float


class GraphContext(BaseModel):
    matched_entities: List[str]
    traversed_edges: List[dict]
    supporting_chunks: List[RetrievedChunk]


class QAResult(BaseModel):
    question: str
    answer: str
    citations: List[str]
    evidence_chunk_ids: List[str] = Field(default_factory=list)
    route: Optional[str] = None
