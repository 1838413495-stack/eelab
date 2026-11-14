from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from app.core.ai import ChatMessage, ModelProviderError, ModelRequest
from app.core.ai_providers import AnthropicProvider, OpenAICompatibleProvider


class StubResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._body = json.dumps(payload).encode()

    def __enter__(self) -> StubResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def test_openai_provider_sends_auth_and_parses_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        captured.append(request)
        return StubResponse(
            {
                "id": "chatcmpl-1",
                "model": "test-model",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provider = OpenAICompatibleProvider(api_key="secret", base_url="http://stub/v1/", timeout_s=7)

    result = provider.complete(
        ModelRequest(messages=[ChatMessage(role="user", content="hello")], model="test-model")
    )

    assert result.content == "ok"
    assert result.usage.total_tokens == 5
    assert captured[0].full_url == "http://stub/v1/chat/completions"
    assert captured[0].get_header("Authorization") == "Bearer secret"
    assert json.loads(captured[0].data) == {
        "model": "test-model",
        "messages": [{"role": "user", "content": "hello"}],
    }


def test_anthropic_provider_maps_system_and_multimodal_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        captured.append(request)
        return StubResponse(
            {
                "id": "msg-1",
                "model": "claude-test",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 4, "output_tokens": 6},
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provider = AnthropicProvider(api_key="secret", base_url="http://stub/v1", timeout_s=7)
    provider.complete(
        ModelRequest(
            messages=[
                ChatMessage(role="system", content="follow rubric"),
                ChatMessage(
                    role="user",
                    content=[{"type": "text", "text": "inspect"}, {"type": "image", "url": "x"}],
                ),
            ],
            model="claude-test",
            max_tokens=100,
        )
    )

    payload = json.loads(captured[0].data)
    assert captured[0].full_url == "http://stub/v1/messages"
    assert captured[0].get_header("X-api-key") == "secret"
    assert payload["system"] == "follow rubric"
    assert payload["messages"][0]["content"][1]["type"] == "image"
    assert payload["max_tokens"] == 100


def test_provider_marks_rate_limit_as_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        raise urllib.error.HTTPError(request.full_url, 429, "slow down", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provider = OpenAICompatibleProvider(api_key="secret", base_url="http://stub", timeout_s=7)

    with pytest.raises(ModelProviderError) as caught:
        provider.complete(ModelRequest(messages=[ChatMessage(role="user", content="hello")]))

    assert caught.value.retryable is True


def test_provider_marks_timeout_with_timeout_code(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        raise TimeoutError("deadline")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provider = OpenAICompatibleProvider(api_key="secret", base_url="http://stub", timeout_s=7)

    with pytest.raises(ModelProviderError) as caught:
        provider.complete(ModelRequest(messages=[ChatMessage(role="user", content="hello")]))

    assert caught.value.error_code == "AI_PROVIDER_TIMEOUT"
