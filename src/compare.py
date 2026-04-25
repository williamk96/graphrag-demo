from __future__ import annotations

import json
from pathlib import Path
from src.answer import answer_with_graph, answer_with_vector
from src.paths import COMPARISONS_PATH, EVAL_QUESTIONS_PATH
from src.retriever_graph import GraphRetriever
from src.retriever_vector import VectorRetriever
from src.router import classify_question


def load_questions(path: str = str(EVAL_QUESTIONS_PATH)) -> list[str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["questions"]


def main() -> None:
    vector = VectorRetriever()
    graph = GraphRetriever()

    results = []

    for question in load_questions():
        route = classify_question(question)

        vector_chunks = vector.retrieve(question, top_k=5)
        vector_result = answer_with_vector(question, vector_chunks)

        graph_ctx = graph.retrieve(question, hops=2)
        graph_result = answer_with_graph(question, graph_ctx)

        results.append(
            {
                "question": question,
                "route": route,
                "vector_answer": vector_result.model_dump(),
                "graph_answer": graph_result.model_dump(),
                "graph_entities": graph_ctx.matched_entities,
                "graph_edges": graph_ctx.traversed_edges,
            }
        )

    COMPARISONS_PATH.parent.mkdir(exist_ok=True)
    COMPARISONS_PATH.write_text(
        json.dumps(results, indent=2),
        encoding="utf-8",
    )
    print("Comparison run complete.")


if __name__ == "__main__":
    main()
