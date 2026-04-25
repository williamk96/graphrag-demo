from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.models import DocumentStatus, JobStatus, RetrievalMode, ScopeMode


class DomainOut(BaseModel):
    id: int
    slug: str
    name: str
    ontology_version: int = 1

    model_config = {"from_attributes": True}


class DomainCreateIn(BaseModel):
    slug: str = Field(min_length=1, max_length=128)


class DomainUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    slug: str | None = Field(default=None, min_length=1, max_length=128)


class DocumentOut(BaseModel):
    id: int
    domain_id: int
    title: str
    filename: str
    status: DocumentStatus
    uploaded_at: datetime

    model_config = {"from_attributes": True}


class PipelineJobOut(BaseModel):
    id: int
    domain_id: int
    document_id: int | None
    status: JobStatus
    stage: str
    detail: str | None
    progress_current: int
    progress_total: int | None
    progress_detail: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SearchResultOut(BaseModel):
    document_id: int
    domain_id: int
    title: str
    filename: str
    preview: str


class ChatMessageIn(BaseModel):
    conversation_id: int | None = None
    domain_id: int | None = None
    content: str = Field(min_length=1)
    retrieval_mode: RetrievalMode = RetrievalMode.hybrid
    scope_mode: ScopeMode = ScopeMode.single_domain
    scoped_domain_ids: list[int] = Field(default_factory=list)


class ChatCitationOut(BaseModel):
    doc_id: str
    title: str
    filename: str
    document_id: int


class ChatMessageEntryOut(BaseModel):
    id: int
    role: str
    content: str
    citations: list[ChatCitationOut] = Field(default_factory=list)
    created_at: datetime


class ConversationListItemOut(BaseModel):
    id: int
    title: str
    title_status: str
    default_domain_id: int | None
    scope_mode: ScopeMode
    last_message_preview: str
    updated_at: datetime


class ConversationDetailOut(BaseModel):
    id: int
    title: str
    title_status: str
    default_domain_id: int | None
    scope_mode: ScopeMode
    messages: list[ChatMessageEntryOut]


class ConversationRenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class ChatMessageOut(BaseModel):
    conversation_id: int
    conversation_title: str
    title_status: str
    answer_text: str
    cited_doc_ids: list[str]
    evidence_chunk_ids: list[str]
    route: Literal["hybrid", "vector", "graph", "unavailable"]
    effective_domain_scope: list[int]
    citations: list[ChatCitationOut]
    memory_ids: list[int] = Field(default_factory=list)


class DomainOntologyOut(BaseModel):
    domain_id: int
    ontology: dict


class DomainStatsOut(BaseModel):
    domain_id: int
    document_count: int
    indexed_document_count: int
    coverage_counts: dict[str, int]
    quality_counts: dict[str, int]


class StarterPromptOut(BaseModel):
    label: str
    prompt: str
    citation_doc_ids: list[str] = Field(default_factory=list)


class DomainInsightOut(BaseModel):
    kind: str
    title: str
    detail: str
    citation_doc_ids: list[str] = Field(default_factory=list)


class MemoryCreateIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    rank_score: float = Field(default=0.5, ge=0.0, le=1.0)
    enabled: bool = True
    source_conversation_id: int | None = None
    source_message_id: int | None = None


class MemoryUpdateIn(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    rank_score: float | None = Field(default=None, ge=0.0, le=1.0)
    enabled: bool | None = None


class MemoryOut(BaseModel):
    id: int
    domain_id: int
    text: str
    rank_score: float
    enabled: bool
    source_conversation_id: int | None
    source_message_id: int | None
    created_at: datetime
    updated_at: datetime
