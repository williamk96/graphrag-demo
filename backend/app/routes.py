from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.models import Document, Domain, JobStatus
from backend.app.schemas import (
    ChatMessageIn,
    ChatMessageOut,
    ConversationDetailOut,
    ConversationListItemOut,
    ConversationRenameIn,
    DomainCreateIn,
    DomainInsightOut,
    DomainOntologyOut,
    DomainUpdateIn,
    DocumentOut,
    DomainOut,
    DomainStatsOut,
    MemoryCreateIn,
    MemoryOut,
    MemoryUpdateIn,
    PipelineJobOut,
    SearchResultOut,
    StarterPromptOut,
)
from backend.app.services.chat import create_chat_response, get_conversation_detail, list_conversations, rename_conversation
from backend.app.services.domain_intelligence import (
    create_memory,
    delete_memory,
    domain_insights,
    get_domain_ontology,
    get_domain_stats,
    list_memories,
    starter_prompts,
    update_domain_ontology,
    update_memory,
)
from backend.app.services.documents import create_domain, create_documents_from_uploads, delete_document, get_document_or_404, get_or_create_domain, update_domain
from backend.app.services.jobs import clear_jobs, delete_job, list_jobs
from backend.app.services.search import search_documents
from backend.app.tasks import enqueue_document_index


router = APIRouter()


@router.get("/healthz")
def healthz(request: Request) -> dict[str, object]:
    return {
        "status": "ok",
        "pgvector_enabled": bool(getattr(request.app.state, "pgvector_enabled", False)),
    }


@router.get("/domains", response_model=list[DomainOut])
def get_domains(db: Session = Depends(get_db)) -> list[Domain]:
    domains = list(db.scalars(select(Domain).order_by(Domain.name.asc())))
    if not domains:
        domains = [get_or_create_domain(db, "default")]
    return domains


@router.post("/domains", response_model=DomainOut)
def post_domain(payload: DomainCreateIn, db: Session = Depends(get_db)) -> Domain:
    return create_domain(db, payload.slug)


@router.patch("/domains/{domain_id}", response_model=DomainOut)
def patch_domain(domain_id: int, payload: DomainUpdateIn, db: Session = Depends(get_db)) -> Domain:
    return update_domain(db, domain_id, name=payload.name, slug=payload.slug)


@router.get("/domains/{domain_id}/ontology", response_model=DomainOntologyOut)
def get_ontology(domain_id: int, db: Session = Depends(get_db)) -> DomainOntologyOut:
    try:
        return get_domain_ontology(db, domain_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/domains/{domain_id}/ontology", response_model=DomainOntologyOut)
def put_ontology(domain_id: int, payload: dict, db: Session = Depends(get_db)) -> DomainOntologyOut:
    try:
        return update_domain_ontology(db, domain_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/domains/{domain_id}/stats", response_model=DomainStatsOut)
def get_stats(domain_id: int, db: Session = Depends(get_db)) -> DomainStatsOut:
    try:
        return get_domain_stats(db, domain_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/domains/{domain_id}/starter-prompts", response_model=list[StarterPromptOut])
def get_starter_prompts(domain_id: int, db: Session = Depends(get_db)) -> list[StarterPromptOut]:
    try:
        return starter_prompts(db, domain_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/domains/{domain_id}/insights", response_model=list[DomainInsightOut])
def get_domain_insights(domain_id: int, db: Session = Depends(get_db)) -> list[DomainInsightOut]:
    try:
        return domain_insights(db, domain_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/domains/{domain_id}/memories", response_model=list[MemoryOut])
def get_memories(domain_id: int, db: Session = Depends(get_db)) -> list[MemoryOut]:
    try:
        return list_memories(db, domain_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/domains/{domain_id}/memories", response_model=MemoryOut)
def post_memory(domain_id: int, payload: MemoryCreateIn, db: Session = Depends(get_db)) -> MemoryOut:
    try:
        return create_memory(db, domain_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/memories/{memory_id}", response_model=MemoryOut)
def patch_memory(memory_id: int, payload: MemoryUpdateIn, db: Session = Depends(get_db)) -> MemoryOut:
    try:
        return update_memory(db, memory_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/memories/{memory_id}", status_code=204)
def remove_memory(memory_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_memory(db, memory_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/domains/{domain_id}/documents", response_model=list[DocumentOut])
def get_documents(
    domain_id: int,
    sort: str = Query(default="uploaded_desc"),
    db: Session = Depends(get_db),
) -> list[Document]:
    stmt = select(Document).where(Document.domain_id == domain_id)
    if sort == "title_asc":
        stmt = stmt.order_by(Document.title.asc())
    elif sort == "title_desc":
        stmt = stmt.order_by(Document.title.desc())
    elif sort == "uploaded_asc":
        stmt = stmt.order_by(Document.uploaded_at.asc())
    else:
        stmt = stmt.order_by(Document.uploaded_at.desc())
    return list(db.scalars(stmt))


@router.post("/domains/{domain_slug}/documents/upload", response_model=list[DocumentOut])
async def upload_documents(
    domain_slug: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> list[Document]:
    documents = await create_documents_from_uploads(db, domain_slug, files)
    for document in documents:
        enqueue_document_index.send(document.id)
    return documents


@router.get("/documents/{document_id}/download")
def download_document(document_id: int, db: Session = Depends(get_db)) -> FileResponse:
    document = get_document_or_404(db, document_id)
    return FileResponse(Path(document.storage_path), filename=document.filename, media_type="application/pdf")


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: int, db: Session = Depends(get_db)) -> Response:
    delete_document(db, document_id)
    return Response(status_code=204)


@router.get("/pipeline/jobs", response_model=list[PipelineJobOut])
def get_pipeline_jobs(domain_id: int | None = None, db: Session = Depends(get_db)):
    return list_jobs(db, domain_id)


@router.delete("/pipeline/jobs/{job_id}", status_code=204)
def remove_pipeline_job(job_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_job(db, job_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@router.delete("/pipeline/jobs", response_model=dict[str, int])
def clear_pipeline_jobs(
    status: str = Query(default="failed"),
    domain_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    try:
        job_status = JobStatus(status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Unsupported job status: {status}") from exc
    deleted = clear_jobs(db, status=job_status, domain_id=domain_id)
    return {"deleted": deleted}


@router.get("/search", response_model=list[SearchResultOut])
def get_search_results(
    q: str,
    domain_id: list[int] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[SearchResultOut]:
    return search_documents(db, q, domain_id)


@router.get("/conversations", response_model=list[ConversationListItemOut])
def get_conversation_list(
    domain_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ConversationListItemOut]:
    return list_conversations(db, domain_id)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: int,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    try:
        return get_conversation_detail(db, conversation_id, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def patch_conversation(
    conversation_id: int,
    payload: ConversationRenameIn,
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    try:
        return rename_conversation(db, conversation_id, payload.title)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/chat/messages", response_model=ChatMessageOut)
def post_chat_message(payload: ChatMessageIn, db: Session = Depends(get_db)) -> ChatMessageOut:
    return create_chat_response(db, payload)
