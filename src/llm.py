from __future__ import annotations

from src.config import get_settings
from src.openai_client import ChatCompletionResult, build_inference_client

_settings = get_settings()
_client = build_inference_client()


def chat_json(system_prompt: str, user_prompt: str) -> str:
    return chat_json_with_usage(system_prompt, user_prompt).text


def chat_json_with_usage(system_prompt: str, user_prompt: str) -> ChatCompletionResult:
    return _client.chat_completion(
        model=_settings.chat_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.0,
    )


def chat_text(system_prompt: str, user_prompt: str) -> str:
    return chat_text_with_usage(system_prompt, user_prompt).text


def chat_text_with_usage(system_prompt: str, user_prompt: str) -> ChatCompletionResult:
    return _client.chat_completion(
        model=_settings.chat_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
    )
