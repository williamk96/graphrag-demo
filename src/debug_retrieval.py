from __future__ import annotations

import argparse
import json

from src.answer import answer_with_graph, answer_with_vector
from src.retriever_graph import GraphRetriever
from src.retriever_vector import VectorRetriever
from src.router import classify_question


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect vector and graph retrieval for a single question.")
    parser.add_argument("--question", required=True, help="Question to run through retrieval")
    parser.add_argument(
        "--mode",
        choices=("vector", "graph", "both"),
        default="both",
        help="Which retrieval path to run",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of vector chunks to retrieve",
    )
    parser.add_argument(
        "--hops",
        type=int,
        default=2,
        help="Number of graph traversal hops",
    )
    parser.add_argument(
        "--with-answer",
        action="store_true",
        help="Also generate grounded answers from the retrieved context",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output",
    )
    return parser.parse_args()


def build_vector_output(question: str, top_k: int, with_answer: bool) -> dict:
    retriever = VectorRetriever()
    chunks = retriever.retrieve(question, top_k=top_k)
    payload: dict[str, object] = {
        "top_k": top_k,
        "chunks": [chunk.model_dump() for chunk in chunks],
    }
    if with_answer:
        payload["answer"] = answer_with_vector(question, chunks).model_dump()
    return payload


def build_graph_output(question: str, hops: int, with_answer: bool) -> dict:
    retriever = GraphRetriever()
    context = retriever.retrieve(question, hops=hops)
    payload: dict[str, object] = {
        "hops": hops,
        "matched_entities": context.matched_entities,
        "traversed_edges": context.traversed_edges,
        "supporting_chunks": [chunk.model_dump() for chunk in context.supporting_chunks],
    }
    if with_answer:
        payload["answer"] = answer_with_graph(question, context).model_dump()
    return payload


def main() -> None:
    args = parse_args()

    result: dict[str, object] = {
        "question": args.question,
        "suggested_route": classify_question(args.question),
    }

    if args.mode in {"vector", "both"}:
        result["vector"] = build_vector_output(args.question, args.top_k, args.with_answer)

    if args.mode in {"graph", "both"}:
        result["graph"] = build_graph_output(args.question, args.hops, args.with_answer)

    if args.pretty:
        print(json.dumps(result, indent=2))
        return

    print(json.dumps(result))


if __name__ == "__main__":
    main()
