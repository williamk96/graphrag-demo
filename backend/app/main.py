from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.db import bootstrap_database, check_pgvector_enabled, try_enable_pgvector
from backend.app.routes import router
from backend.app.services.storage import ensure_storage_layout


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_storage_layout()
    try_enable_pgvector()
    app.state.pgvector_enabled = check_pgvector_enabled()
    bootstrap_database()
    yield


app = FastAPI(title="GraphRAG MVP API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
