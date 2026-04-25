from __future__ import annotations

from collections import defaultdict

from neo4j import GraphDatabase
from src.config import get_settings

_settings = get_settings()


class Neo4jStore:
    def __init__(self) -> None:
        self.driver = GraphDatabase.driver(
            _settings.neo4j_uri,
            auth=(_settings.neo4j_username, _settings.neo4j_password),
        )

    def close(self) -> None:
        self.driver.close()

    def reset(self) -> None:
        query = '''
        MATCH (n)
        DETACH DELETE n
        '''
        with self.driver.session() as session:
            session.run(query)

    def delete_document_payload(self, doc_id: str, domain_id: int | None = None) -> None:
        relationship_query = '''
        MATCH (d:Document {doc_id: $doc_id})-[:HAS_CHUNK]->(c:Chunk)
        WHERE $domain_id IS NULL OR d.domain_id = $domain_id
        WITH collect(c.chunk_id) AS chunk_ids
        UNWIND chunk_ids AS chunk_id
        MATCH ()-[r]->()
        WHERE r.chunk_id = chunk_id
        DELETE r
        '''
        document_query = '''
        MATCH (d:Document {doc_id: $doc_id})-[:HAS_CHUNK]->(c:Chunk)
        WHERE $domain_id IS NULL OR d.domain_id = $domain_id
        OPTIONAL MATCH (c)-[m:MENTIONS]->()
        DELETE m
        WITH DISTINCT c, d
        DETACH DELETE c
        WITH d
        DETACH DELETE d
        '''
        with self.driver.session() as session:
            session.run(relationship_query, doc_id=doc_id, domain_id=domain_id)
            session.run(document_query, doc_id=doc_id, domain_id=domain_id)

    def create_constraints(self) -> None:
        queries = [
            "CREATE CONSTRAINT doc_id IF NOT EXISTS FOR (d:Document) REQUIRE d.doc_id IS UNIQUE",
            "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.chunk_id IS UNIQUE",
            "CREATE CONSTRAINT entity_name IF NOT EXISTS FOR (e:Entity) REQUIRE e.canonical_name IS UNIQUE",
        ]
        with self.driver.session() as session:
            for q in queries:
                session.run(q)

    def write_chunk_payload(
        self,
        *,
        doc_id: str,
        chunk_id: str,
        text: str,
        chunk_index: int,
        domain_id: int | None = None,
        ontology_version: int | None = None,
        entities: list[dict[str, str]] | None = None,
        relationships: list[dict[str, str]] | None = None,
    ) -> None:
        entities = entities or []
        relationships = relationships or []

        chunk_query = '''
        MERGE (d:Document {doc_id: $doc_id})
        SET d.domain_id = $domain_id, d.ontology_version = $ontology_version
        MERGE (c:Chunk {chunk_id: $chunk_id})
        SET c.text = $text, c.chunk_index = $chunk_index, c.domain_id = $domain_id, c.ontology_version = $ontology_version
        MERGE (d)-[:HAS_CHUNK]->(c)
        '''
        entity_query = '''
        MATCH (c:Chunk {chunk_id: $chunk_id})
        UNWIND $entities AS entity
        MERGE (e:Entity {canonical_name: entity.canonical_name})
        SET e.entity_type = entity.entity_type, e.domain_id = $domain_id, e.ontology_version = $ontology_version
        MERGE (c)-[:MENTIONS]->(e)
        '''

        def _write(tx: object) -> None:
            tx.run(
                chunk_query,
                doc_id=doc_id,
                chunk_id=chunk_id,
                text=text,
                chunk_index=chunk_index,
                domain_id=domain_id,
                ontology_version=ontology_version,
            )
            if entities:
                tx.run(
                    entity_query,
                    chunk_id=chunk_id,
                    entities=entities,
                    domain_id=domain_id,
                    ontology_version=ontology_version,
                )

            relationships_by_type: dict[str, list[dict[str, str]]] = defaultdict(list)
            for rel in relationships:
                relationships_by_type[rel["rel_type"]].append(rel)

            for rel_type, rel_rows in relationships_by_type.items():
                rel_query = f'''
                UNWIND $relationships AS rel
                MERGE (a:Entity {{canonical_name: rel.source}})
                MERGE (b:Entity {{canonical_name: rel.target}})
                MERGE (a)-[r:{rel_type}]->(b)
                SET r.evidence = rel.evidence, r.chunk_id = rel.chunk_id
                SET r.domain_id = $domain_id, r.ontology_version = $ontology_version
                '''
                tx.run(
                    rel_query,
                    relationships=[
                        {
                            "source": rel["source"],
                            "target": rel["target"],
                            "evidence": rel["evidence"],
                            "chunk_id": rel.get("chunk_id") or chunk_id,
                        }
                        for rel in rel_rows
                    ],
                    domain_id=domain_id,
                    ontology_version=ontology_version,
                )

        with self.driver.session() as session:
            session.execute_write(_write)

    def add_chunk(self, doc_id: str, chunk_id: str, text: str, chunk_index: int, domain_id: int | None = None) -> None:
        query = '''
        MERGE (d:Document {doc_id: $doc_id})
        SET d.domain_id = $domain_id
        MERGE (c:Chunk {chunk_id: $chunk_id})
        SET c.text = $text, c.chunk_index = $chunk_index, c.domain_id = $domain_id
        MERGE (d)-[:HAS_CHUNK]->(c)
        '''
        with self.driver.session() as session:
            session.run(query, doc_id=doc_id, chunk_id=chunk_id, text=text, chunk_index=chunk_index, domain_id=domain_id)

    def add_entity_mention(self, chunk_id: str, canonical_name: str, entity_type: str) -> None:
        query = '''
        MATCH (c:Chunk {chunk_id: $chunk_id})
        MERGE (e:Entity {canonical_name: $canonical_name})
        SET e.entity_type = $entity_type
        MERGE (c)-[:MENTIONS]->(e)
        '''
        with self.driver.session() as session:
            session.run(query, chunk_id=chunk_id, canonical_name=canonical_name, entity_type=entity_type)

    def add_relationship(self, source: str, target: str, rel_type: str, evidence: str, chunk_id: str) -> None:
        query = f'''
        MERGE (a:Entity {{canonical_name: $source}})
        MERGE (b:Entity {{canonical_name: $target}})
        MERGE (a)-[r:{rel_type}]->(b)
        SET r.evidence = $evidence, r.chunk_id = $chunk_id
        '''
        with self.driver.session() as session:
            session.run(query, source=source, target=target, evidence=evidence, chunk_id=chunk_id)

    def lookup_entities(self, names: list[str]) -> list[str]:
        normalized_names = [n.strip().lower() for n in names if n.strip()]
        if not normalized_names:
            return []

        exact_query = '''
        MATCH (e:Entity)
        WHERE toLower(e.canonical_name) IN $names
        RETURN e.canonical_name AS name
        ORDER BY size(e.canonical_name) ASC
        LIMIT 10
        '''
        fuzzy_query = '''
        MATCH (e:Entity)
        WHERE any(name IN $names WHERE toLower(e.canonical_name) CONTAINS name OR name CONTAINS toLower(e.canonical_name))
        RETURN e.canonical_name AS name,
               reduce(score = 0, name IN $names |
                   score +
                   CASE
                       WHEN toLower(e.canonical_name) = name THEN 100
                       WHEN toLower(e.canonical_name) CONTAINS name THEN 10
                       WHEN name CONTAINS toLower(e.canonical_name) THEN 5
                       ELSE 0
                   END
               ) AS score
        ORDER BY score DESC, size(e.canonical_name) ASC
        LIMIT 10
        '''
        with self.driver.session() as session:
            exact_rows = list(session.run(exact_query, names=normalized_names))
            if exact_rows:
                return [r["name"] for r in exact_rows]

            fuzzy_rows = session.run(fuzzy_query, names=normalized_names)
            return [r["name"] for r in fuzzy_rows]

    def get_subgraph(self, entity_names: list[str], hops: int = 2, domain_ids: list[int] | None = None) -> list[dict]:
        if not entity_names:
            return []

        query = f'''
        MATCH p=(seed:Entity)-[rels*1..{hops}]-(other:Entity)
        WHERE seed.canonical_name IN $entity_names
          AND all(rel IN rels WHERE type(rel) IN [
              'RELATES_TO', 'DEPENDS_ON', 'OWNED_BY', 'AFFECTS', 'PART_OF', 'REPORTED_IN',
              'MITIGATES', 'DUPLICATES', 'GAPS', 'FUNDED_BY', 'ALIGNED_TO', 'SUPERSEDES',
              'IMPLEMENTS', 'CONFLICTS_WITH', 'ASSIGNS_RESPONSIBILITY_TO', 'RECOMMENDS',
              'CORRECTIVE_ACTION_FOR', 'OWNED_ACTION_BY', 'RECURS_WITH'
          ])
        UNWIND rels AS rel
        OPTIONAL MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk {{chunk_id: rel.chunk_id}})
        WHERE $domain_ids IS NULL OR d.domain_id IN $domain_ids
        WITH DISTINCT
            startNode(rel) AS source_node,
            endNode(rel) AS target_node,
            type(rel) AS rel_type,
            rel.evidence AS evidence,
            rel.chunk_id AS chunk_id,
            d.doc_id AS doc_id
        WHERE $domain_ids IS NULL OR doc_id IS NOT NULL
        RETURN
            source_node.canonical_name AS source,
            source_node.entity_type AS source_type,
            rel_type,
            target_node.canonical_name AS target,
            target_node.entity_type AS target_type,
            evidence,
            chunk_id,
            doc_id
        ORDER BY source, rel_type, target
        LIMIT 100
        '''
        with self.driver.session() as session:
            rows = session.run(query, entity_names=entity_names, domain_ids=domain_ids)
            return [dict(r) for r in rows]

    def get_supporting_chunks(self, entity_names: list[str], limit: int = 8, domain_ids: list[int] | None = None) -> list[dict]:
        if not entity_names:
            return []

        query = '''
        MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:MENTIONS]->(e:Entity)
        WHERE e.canonical_name IN $entity_names
          AND ($domain_ids IS NULL OR d.domain_id IN $domain_ids)
        WITH d, c, count(DISTINCT e) AS matched_entities
        RETURN
            c.chunk_id AS chunk_id,
            d.doc_id AS doc_id,
            c.text AS text,
            matched_entities
        ORDER BY matched_entities DESC, c.chunk_index ASC
        LIMIT $limit
        '''
        with self.driver.session() as session:
            rows = session.run(query, entity_names=entity_names, limit=limit, domain_ids=domain_ids)
            return [dict(r) for r in rows]

    def get_chunks_by_ids(self, chunk_ids: list[str], limit: int = 8, domain_ids: list[int] | None = None) -> list[dict]:
        normalized_chunk_ids = [chunk_id for chunk_id in chunk_ids if chunk_id]
        if not normalized_chunk_ids:
            return []

        query = '''
        MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)
        WHERE c.chunk_id IN $chunk_ids
          AND ($domain_ids IS NULL OR d.domain_id IN $domain_ids)
        RETURN
            c.chunk_id AS chunk_id,
            d.doc_id AS doc_id,
            c.text AS text
        LIMIT $limit
        '''
        with self.driver.session() as session:
            rows = session.run(query, chunk_ids=normalized_chunk_ids, limit=limit, domain_ids=domain_ids)
            return [dict(r) for r in rows]
