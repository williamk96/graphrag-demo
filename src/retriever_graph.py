from __future__ import annotations

import json
from src.llm import chat_json
from src.models import GraphContext, RetrievedChunk
from src.neo4j_store import Neo4jStore


ENTITY_PROMPT = '''
Extract likely entity names from the question.
Return JSON only:
{"entities": ["..."]}
'''


class GraphRetriever:
    def __init__(self) -> None:
        self.store = Neo4jStore()

    def extract_query_entities(self, question: str) -> list[str]:
        raw = chat_json(ENTITY_PROMPT, question)
        data = json.loads(raw)
        return [value.strip() for value in data.get("entities", []) if value.strip()]

    def retrieve(self, question: str, hops: int = 2, domain_ids: list[int] | None = None) -> GraphContext:
        names = self.extract_query_entities(question)
        matched = self.store.lookup_entities(names)
        subgraph = self.store.get_subgraph(matched, hops=hops, domain_ids=domain_ids)
        edge_chunk_ids = [edge.get("chunk_id") for edge in subgraph if edge.get("chunk_id")]
        chunk_rows = self.store.get_chunks_by_ids(edge_chunk_ids, limit=8, domain_ids=domain_ids)
        mention_chunk_rows = self.store.get_supporting_chunks(matched, limit=8, domain_ids=domain_ids)

        merged_rows: list[dict] = []
        seen_chunk_ids: set[str] = set()
        for row in chunk_rows:
            chunk_id = row["chunk_id"]
            if chunk_id in seen_chunk_ids:
                continue
            merged_rows.append({**row, "matched_entities": 2})
            seen_chunk_ids.add(chunk_id)

        for row in mention_chunk_rows:
            chunk_id = row["chunk_id"]
            if chunk_id in seen_chunk_ids:
                continue
            merged_rows.append(row)
            seen_chunk_ids.add(chunk_id)

        chunks = [
            RetrievedChunk(
                chunk_id=row["chunk_id"],
                doc_id=row["doc_id"],
                text=row["text"],
                score=float(row.get("matched_entities", 1)),
            )
            for row in merged_rows[:8]
        ]

        return GraphContext(
            matched_entities=matched,
            traversed_edges=subgraph,
            supporting_chunks=chunks,
        )
