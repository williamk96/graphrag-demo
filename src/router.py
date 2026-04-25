from __future__ import annotations

import json
from src.llm import chat_json


ROUTER_PROMPT = '''
Classify the user's question into one of:
- local
- relational
- global

Return JSON only:
{"route": "local|relational|global"}
'''


def classify_question(question: str) -> str:
    raw = chat_json(ROUTER_PROMPT, question)
    data = json.loads(raw)
    route = data.get("route", "local")
    if route not in {"local", "relational", "global"}:
        return "local"
    return route
