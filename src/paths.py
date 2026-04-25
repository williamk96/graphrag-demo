from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Source documents downloaded from external systems.
RAW_PDF_DIR = PROJECT_ROOT / "data" / "raw"

# Normalized text corpus derived from raw documents.
NORMALIZED_DATA_DIR = PROJECT_ROOT / "data" / "normalized"
TEXT_CORPUS_DIR = NORMALIZED_DATA_DIR

# Derived artifacts produced by local processing and evaluation.
VECTOR_STORE_PATH = PROJECT_ROOT / "data" / "processed" / "vector_store.json"
GRAPH_INGEST_METADATA_PATH = PROJECT_ROOT / "data" / "processed" / "graph_ingest_metadata.json"
EVAL_QUESTIONS_PATH = PROJECT_ROOT / "data" / "eval" / "questions.json"
COMPARISONS_PATH = PROJECT_ROOT / "outputs" / "comparisons.json"
