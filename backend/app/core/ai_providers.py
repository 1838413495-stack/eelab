"""供应商 HTTP 客户端实现。"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from app.core.ai import ModelProviderError, ModelRequest, ModelResponse, Usage
from app.core.config import Settings
from app.core.errors import ErrorCode


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(self, *, api_key: str, base_url: str, timeout_s: float) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def complete(self, request: ModelRequest) -> ModelResponse:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [{"role": item.role, "content": item.content} for item in request.messages],
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        body = json.dumps(payload).encode("utf-8")
        http_request = urllib.request.Request(
            f"{self._base_url}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self._timeout_s) as response:
                result = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or exc.code >= 500
            detail = exc.read().decode("utf-8", errors="replace")
            raise ModelProviderError(
                f"{self.name} HTTP {exc.code}: {detail[:500]}", retryable=retryable
            ) from exc
        except TimeoutError as exc:
            raise ModelProviderError(
                f"{self.name} request timed out: {exc}",
                error_code=ErrorCode.AI_PROVIDER_TIMEOUT.value,
            ) from exc
        except (urllib.error.URLError, json.JSONDecodeError) as exc:
            raise ModelProviderError(f"{self.name} request failed: {exc}") from exc

        try:
            choice = result["choices"][0]
            usage = result.get("usage", {})
            return ModelResponse(
                provider=self.name,
                model=result.get("model", request.model or ""),
                content=choice["message"]["content"],
                usage=Usage(
                    input_tokens=int(usage.get("prompt_tokens", 0)),
                    output_tokens=int(usage.get("completion_tokens", 0)),
                ),
                finish_reason=choice.get("finish_reason"),
                request_id=result.get("id"),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModelProviderError(
                f"{self.name} returned an invalid response", retryable=False
            ) from exc


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, *, api_key: str, base_url: str, timeout_s: float) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def complete(self, request: ModelRequest) -> ModelResponse:
        system_messages = [
            item.content
            for item in request.messages
            if item.role == "system" and isinstance(item.content, str)
        ]
        messages = [
            {"role": item.role, "content": item.content}
            for item in request.messages
            if item.role != "system"
        ]
        payload: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens or 4096,
            "messages": messages,
        }
        if system_messages:
            payload["system"] = "\n\n".join(system_messages)
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        http_request = urllib.request.Request(
            f"{self._base_url}/messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self._timeout_s) as response:
                result = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or exc.code >= 500
            detail = exc.read().decode("utf-8", errors="replace")
            raise ModelProviderError(
                f"{self.name} HTTP {exc.code}: {detail[:500]}", retryable=retryable
            ) from exc
        except TimeoutError as exc:
            raise ModelProviderError(
                f"{self.name} request timed out: {exc}",
                error_code=ErrorCode.AI_PROVIDER_TIMEOUT.value,
            ) from exc
        except (urllib.error.URLError, json.JSONDecodeError) as exc:
            raise ModelProviderError(f"{self.name} request failed: {exc}") from exc

        try:
            content = "".join(
                block["text"] for block in result["content"] if block.get("type") == "text"
            )
            usage = result.get("usage", {})
            return ModelResponse(
                provider=self.name,
                model=result.get("model", request.model or ""),
                content=content,
                usage=Usage(
                    input_tokens=int(usage.get("input_tokens", 0)),
                    output_tokens=int(usage.get("output_tokens", 0)),
                ),
                finish_reason=result.get("stop_reason"),
                request_id=result.get("id"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ModelProviderError(
                f"{self.name} returned an invalid response", retryable=False
            ) from exc


def build_provider(
    provider: str, settings: Settings
) -> OpenAICompatibleProvider | AnthropicProvider:
    if provider == "openai":
        if settings.ai_openai_api_key is None:
            raise ModelProviderError("AI_OPENAI_API_KEY is not configured", retryable=False)
        return OpenAICompatibleProvider(
            api_key=settings.ai_openai_api_key.get_secret_value(),
            base_url=settings.ai_openai_base_url,
            timeout_s=settings.ai_timeout_s,
        )
    if provider == "anthropic":
        if settings.ai_anthropic_api_key is None:
            raise ModelProviderError("AI_ANTHROPIC_API_KEY is not configured", retryable=False)
        return AnthropicProvider(
            api_key=settings.ai_anthropic_api_key.get_secret_value(),
            base_url=settings.ai_anthropic_base_url,
            timeout_s=settings.ai_timeout_s,
        )
    raise ModelProviderError(f"Unsupported AI provider: {provider}", retryable=False)
