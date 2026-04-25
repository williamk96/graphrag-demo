from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import time

import requests

from src.config import get_settings


@dataclass(frozen=True)
class UsageInfo:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class ChatCompletionResult:
    text: str
    usage: UsageInfo


@dataclass(frozen=True)
class EmbeddingsResult:
    vectors: list[list[float]]
    usage: UsageInfo


class InferenceClient:
    def chat_completion(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> ChatCompletionResult:
        raise NotImplementedError

    def embeddings(self, *, model: str, input_texts: list[str]) -> EmbeddingsResult:
        raise NotImplementedError


class FoundryInferenceClient(InferenceClient):
    _RETRYABLE_STATUS_CODES = {500, 502, 503, 504}

    def __init__(self) -> None:
        settings = get_settings()
        self._base_url = settings.foundry_url
        self._chat_url = f"{self._base_url}/api/v2/llm/proxy/openai/v1/chat/completions"
        self._embeddings_url = f"{self._base_url}/api/v2/llm/proxy/openai/v1/embeddings"
        self._headers = {
            "Authorization": f"Bearer {settings.foundry_pat}",
            "Content-Type": "application/json",
        }
        self._verify = self._build_verify_arg(settings.foundry_verify_ssl, settings.foundry_cert_file)

    @staticmethod
    def _build_verify_arg(verify_ssl: bool, cert_file: str | None) -> bool | str:
        if not verify_ssl:
            return False
        if cert_file:
            return cert_file
        return True

    @staticmethod
    def _is_retryable_error(exc: BaseException) -> bool:
        return isinstance(
            exc,
            (
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ),
        )

    def _post(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        last_error: BaseException | None = None
        for attempt in range(3):
            try:
                response = requests.post(
                    url,
                    headers=self._headers,
                    json=payload,
                    verify=self._verify,
                    timeout=120,
                )
            except BaseException as exc:
                last_error = exc
                if attempt == 2 or not self._is_retryable_error(exc):
                    raise
                time.sleep(0.5 * (attempt + 1))
                continue

            if response.status_code == 200:
                return response.json()

            body = response.text.strip()
            if len(body) > 500:
                body = f"{body[:497]}..."

            if response.status_code in self._RETRYABLE_STATUS_CODES and attempt < 2:
                last_error = RuntimeError(
                    f"Foundry request failed with status {response.status_code}: {body}"
                )
                time.sleep(0.5 * (attempt + 1))
                continue

            raise RuntimeError(f"Foundry request failed with status {response.status_code}: {body}")

        if last_error is not None:
            raise RuntimeError("Foundry request failed after retries") from last_error
        raise RuntimeError("Foundry request failed without a response")

    @staticmethod
    def _parse_usage(result: dict[str, Any]) -> UsageInfo:
        usage = result.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
        completion_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0
        total_tokens = usage.get("total_tokens", 0) or 0
        if total_tokens == 0:
            total_tokens = prompt_tokens + completion_tokens
        return UsageInfo(
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    def chat_completion(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> ChatCompletionResult:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if temperature is not None:
            payload["temperature"] = temperature

        result = self._post(self._chat_url, payload)
        try:
            return ChatCompletionResult(
                text=result["choices"][0]["message"]["content"],
                usage=self._parse_usage(result),
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected Foundry chat response shape: {result!r}") from exc

    def embeddings(self, *, model: str, input_texts: list[str]) -> EmbeddingsResult:
        payload = {
            "model": model,
            "input": input_texts,
        }
        result = self._post(self._embeddings_url, payload)
        try:
            return EmbeddingsResult(
                vectors=[item["embedding"] for item in result["data"]],
                usage=self._parse_usage(result),
            )
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"Unexpected Foundry embeddings response shape: {result!r}") from exc


def build_inference_client() -> InferenceClient:
    settings = get_settings()
    if settings.llm_provider == "foundry":
        return FoundryInferenceClient()
    raise ValueError(
        f"Unsupported LLM_PROVIDER {settings.llm_provider!r}. Only 'foundry' is implemented in this project."
    )
