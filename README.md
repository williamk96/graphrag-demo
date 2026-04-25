# GraphRAG Demo

A demo-first GraphRAG pipeline that compares:

1. baseline vector RAG
2. graph-aware retrieval + LLM answer generation

## What this repo is for

This is designed to help you demonstrate where graph-aware retrieval adds value over legacy vector RAG, especially for:

- relationship-heavy questions
- multi-hop reasoning
- cross-document synthesis
- ownership and dependency tracing

## Setup

1. Create and activate a virtual environment
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env`
4. Configure Palantir Foundry access for both chat completions and embeddings:
   ```bash
   LLM_PROVIDER=foundry
   FOUNDRY_URL=https://your-foundry-host
   FOUNDRY_PAT=your_pat_here
   FOUNDRY_VERIFY_SSL=true
   FOUNDRY_CERT_FILE=
   CHAT_MODEL=your-chat-model
   EMBEDDING_MODEL=your-embedding-model
   ```
5. If your Foundry instance uses an internal CA, set `FOUNDRY_CERT_FILE` to the PEM/CA bundle path. Leave it empty to use the system trust store.
6. Make sure Neo4j is reachable and your credentials are valid
7. Bring your own unstructured source dataset and place the raw files in `data/raw/`
8. Normalize the source documents into `.txt` files in `data/normalized/`

## Data Layout

- `data/raw/`: source PDFs and other original raw documents
- `data/normalized/`: normalized `.txt` corpus used for vector and graph ingest
- `data/processed/`: derived machine artifacts such as vector indexes and other generated intermediate outputs
- `data/eval/`: evaluation inputs such as question sets used for comparison runs
- `outputs/comparisons.json`: generated compare output

## Pipelines

### Ingestion pipeline

1. Raw PDFs in `data/raw/` are converted into normalized text files in `data/normalized/` by `src.normalize_pdfs`.
2. The normalized text is split into overlapping chunks by `src.chunking`.
3. Vector ingest in `src.ingest_vector` sends chunk text to the embedding service.
   LLM/embedding usage: `src.embeddings` -> `src.openai_client` -> Foundry embeddings endpoint.
4. The returned embeddings are written into the local JSON vector store at `data/processed/vector_store.json`.
5. Graph ingest in `src.ingest_graph` sends each chunk to the chat inference service for entity and relationship extraction.
   LLM/embedding usage: `src.extract_graph` -> `src.llm` -> `src.openai_client` -> Foundry chat completions endpoint.
6. Extracted entities, relationships, and chunk text are written into Neo4j by `src.neo4j_store`.

In short:

```text
PDF -> normalized text -> chunks
     -> embeddings -> local vector store JSON
     -> chat extraction -> Neo4j graph
```

### Retrieval pipeline

Vector retrieval path:

1. The user question is embedded through the embedding service.
   LLM/embedding usage: `src.retriever_vector` -> `src.vector_store` -> `src.embeddings` -> Foundry embeddings endpoint.
2. The question embedding is compared against stored chunk embeddings with cosine similarity.
3. Top matching chunks are passed to the answer-generation prompt.
4. The answer prompt is sent to the chat inference service.
   LLM/embedding usage: `src.answer` -> `src.llm` -> Foundry chat completions endpoint.

Graph retrieval path:

1. The user question is sent to the chat inference service to extract likely query entities.
   LLM/embedding usage: `src.retriever_graph` -> `src.llm` -> Foundry chat completions endpoint.
2. Those entities are matched against Neo4j entities.
3. Neo4j is traversed outward by hop count to collect relationship evidence and supporting chunks.
4. The structured graph context plus supporting chunks are passed to the answer-generation prompt.
5. The answer prompt is sent to the chat inference service.
   LLM/embedding usage: `src.answer` -> `src.llm` -> Foundry chat completions endpoint.

In short:

```text
Question
  -> embedding lookup -> top vector chunks -> chat answer
  -> entity extraction -> Neo4j traversal -> supporting chunks -> chat answer
```

### Where model calls happen

- Embedding service is used during vector ingest and vector retrieval.
- Chat inference service is used during graph extraction, route classification, graph entity extraction, and final answer generation.
- Neo4j is only used for graph storage and graph retrieval, not for embedding search.

## Run

```bash
python -m src.normalize_pdfs
python -m src.ingest_vector --show-usage-costs
python -m src.ingest_graph --show-usage-costs
python -m src.debug_retrieval --question "What does the corpus say about the American Red Cross?" --mode both --pretty
python -m src.compare
```

This repo does not maintain a downloader sidecar. Dataset acquisition and normalization are expected to happen outside the app, then the resulting files are placed into the `data/` folders above.

## MVP Product Scaffold

This repo now also includes a product-oriented scaffold intended to replace the Streamlit PoC for the next stage:

- `frontend/`: React SPA with `Documents`, `Chat`, and `Pipeline` routes
- `backend/`: FastAPI API, domain-aware persistence models, upload/download endpoints, search, chat, and job tracking
- `docker-compose.yml`: multi-container development stack for:
  - frontend
  - api
  - worker
  - postgres
  - redis
  - neo4j

### Container Images

- `neo4j`: `dhi.io/neo4j:5-debian13-dev`
- `postgres`: `pgvector/pgvector:pg18-trixie`
- `redis`: `dhi.io/redis:8-debian13-dev`
- Python base image for API/worker: `dhi.io/python:3-alpine3.23-sfw-dev`

For the DHI Redis image, the Compose stack disables Redis protected mode at container startup so the API and worker can connect over the internal Docker network. This is acceptable for the local MVP stack because Redis is not published on a host port.

### pgvector Requirement

The scaffold now uses `pgvector/pgvector:pg18-trixie` so PostgreSQL 18 and the `vector` extension are aligned out of the box. The database init script still runs `CREATE EXTENSION IF NOT EXISTS vector;` during first-time database initialization.

The longer-term plan is to reproduce this working PostgreSQL 18 + pgvector setup as a Docker Hardened Image once the rest of the scaffold is validated.

For PostgreSQL 18+, the container data volume must be mounted at `/var/lib/postgresql`, not `/var/lib/postgresql/data`, because the image manages a version-specific subdirectory layout internally.

### Bring Up The MVP Stack

```bash
docker compose up --build
```

Default local endpoints:

- frontend: `http://localhost:3000`
- api: `http://localhost:8000`
- neo4j browser: `http://localhost:7474`

### Current State Of The Scaffold

The new app stack is intentionally a foundation layer, not a finished product:

- the React app provides the routed shell and core UX structure
- the FastAPI app provides domain-aware models and upload/search/chat/job endpoints
- the worker performs real document indexing into Postgres and Neo4j
- the active MVP retrieval path is now domain-scoped through the backend stack

## Suggested first corpus

Use 20–50 text files with repeated entities and real relationships, for example:

- status reports
- incident reports
- requirements documents
- technical design notes
- org / ownership notes

## Notes

- This MVP uses a simple local JSON vector store for the baseline
- It uses Neo4j directly for graph storage
- It sends both chat completions and embeddings through the Foundry OpenAI-compatible proxy endpoints
- The optional `--show-usage-costs` flag prints rough usage and USD estimates based on OpenAI public pricing, not Foundry billing
- It keeps the ontology intentionally small so you can prove value fast
