from __future__ import annotations

import json
from json import JSONDecodeError
from pydantic import ValidationError
from src.llm import chat_json, chat_json_with_usage
from src.openai_client import UsageInfo
from src.models import ExtractionResult


SYSTEM_PROMPT = '''
You extract a knowledge graph from technical, operational, and program documents.

Return valid JSON only.

Schema:
{
  "entities": [
    {
      "name": "string",
      "entity_type": "Person|Organization|System|Requirement|Risk|Event|Location|Other",
      "aliases": ["string"]
    }
  ],
  "relationships": [
    {
      "source": "string",
      "target": "string",
      "rel_type": "RELATES_TO|DEPENDS_ON|OWNED_BY|AFFECTS|PART_OF|REPORTED_IN",
      "evidence": "string"
    }
  ]
}

Rules:
- Only include entities clearly supported by the text.
- Only include relationships explicitly supported by the text.
- Keep evidence short and directly quoted from the text.
- Prefer concrete named entities over vague abstractions.
'''

RETRY_SUFFIX = """

Your previous response was not valid for the required schema.
Return only a single valid JSON object with keys "entities" and "relationships".
Do not wrap the JSON in markdown or commentary.
Every item in "relationships" must contain exactly these string fields:
- "source"
- "target"
- "rel_type"
- "evidence"
Do not place entity objects with fields like "name" or "aliases" inside "relationships".
"""


def _accumulate_usage(total: UsageInfo, current: UsageInfo) -> UsageInfo:
    return UsageInfo(
        input_tokens=total.input_tokens + current.input_tokens,
        output_tokens=total.output_tokens + current.output_tokens,
        total_tokens=total.total_tokens + current.total_tokens,
    )


def _extract_json_object(payload: str) -> dict:
    text = payload.strip()
    if not text:
        raise JSONDecodeError("empty response", payload, 0)

    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        return json.loads(text)
    except JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def extract_graph_from_chunk(text: str) -> ExtractionResult:
    payload = chat_json(SYSTEM_PROMPT, text)
    data = _extract_json_object(payload)
    return ExtractionResult.model_validate(data)


def extract_graph_from_chunk_with_usage(text: str) -> tuple[ExtractionResult, UsageInfo]:
    usage = UsageInfo()
    last_error: JSONDecodeError | ValidationError | None = None

    for attempt in range(3):
        prompt = text if attempt == 0 else f"{text}{RETRY_SUFFIX}"
        result = chat_json_with_usage(SYSTEM_PROMPT, prompt)
        usage = _accumulate_usage(usage, result.usage)
        try:
            data = _extract_json_object(result.text)
            return ExtractionResult.model_validate(data), usage
        except (JSONDecodeError, ValidationError) as exc:
            last_error = exc

    if last_error is None:
        raise RuntimeError("graph extraction failed without a parse error")
    raise last_error
