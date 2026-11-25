from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from app.core.ai import ChatMessage, ModelProviderError, ModelRequest
from app.core.ai_gateway import ModelGateway
from app.core.ai_providers import AnthropicProvider, OpenAICompatibleProvider, build_provider
from app.core.config import Settings
from app.db.ai_audit import AiModelCallLog, ModelCallStatus


class StubResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._body = json.dumps(payload).encode()

    def __enter__(self) -> StubResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class AuditCollector:
    def __init__(self) -> None:
        self.logs: list[AiModelCallLog] = []

    def add(self, log: AiModelCallLog) -> None:
        self.logs.append(log)


def openai_body(content: str = "ok") -> dict[str, object]:
    return {
        "id": "chatcmpl-live",
        "model": "gpt-test",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }


def anthropic_body(content: str = "ok") -> dict[str, object]:
    return {
        "id": "msg-live",
        "model": "claude-test",
        "content": [{"type": "text", "text": content}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 5, "output_tokens": 9},
    }


def live_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "ai_default_provider": "openai",
        "ai_default_model": "gpt-test",
        "ai_fallback_providers": ["anthropic"],
        "ai_max_retries": 2,
        "ai_retry_backoff_s": 0,
        "ai_timeout_s": 5,
        "ai_openai_base_url": "http://stub-openai/v1",
        "ai_openai_api_key": "sk-live-openai",
        "ai_anthropic_base_url": "http://stub-anthropic/v1",
        "ai_anthropic_api_key": "sk-live-anthropic",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_build_provider_returns_configured_providers() -> None:
    settings = live_settings()

    assert isinstance(build_provider("openai", settings), OpenAICompatibleProvider)
    assert isinstance(build_provider("anthropic", settings), AnthropicProvider)


def test_build_provider_missing_key_is_permanent() -> None:
    settings = live_settings(ai_openai_api_key=None)

    with pytest.raises(ModelProviderError) as openai_caught:
        build_provider("openai", settings)
    assert openai_caught.value.retryable is False
    assert "AI_OPENAI_API_KEY" in str(openai_caught.value)

    settings = live_settings(ai_anthropic_api_key=None)
    with pytest.raises(ModelProviderError) as anthropic_caught:
        build_provider("anthropic", settings)
    assert anthropic_caught.value.retryable is False
    assert "AI_ANTHROPIC_API_KEY" in str(anthropic_caught.value)


def test_build_provider_unsupported_name_is_permanent() -> None:
    with pytest.raises(ModelProviderError, match="Unsupported AI provider") as caught:
        build_provider("gemini", live_settings())
    assert caught.value.retryable is False


def test_gateway_falls_back_openai_to_anthropic_over_real_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """默认工厂（无 provider_factory 注入）走真 provider 类的完整降级链。"""
    captured: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        captured.append(request)
        if "stub-openai" in request.full_url:
            raise urllib.error.HTTPError(
                request.full_url,
                429,
                "slow down",
                {},
                None,  # type: ignore[arg-type]
            )
        return StubResponse(anthropic_body("from-claude"))

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    collector = AuditCollector()
    gateway = ModelGateway(live_settings(ai_max_retries=1), audit_session=collector)

    result = gateway.complete(
        ModelRequest(messages=[ChatMessage(role="user", content="hello")]),
        operation="review.scoring",
    )

    assert result.provider == "anthropic"
    assert result.content == "from-claude"
    openai_calls = [r for r in captured if "stub-openai" in r.full_url]
    anthropic_calls = [r for r in captured if "stub-anthropic" in r.full_url]
    assert len(openai_calls) == 2  # ai_max_retries=1 → 首发 + 1 次重试
    assert len(anthropic_calls) == 1
    assert openai_calls[0].get_header("Authorization") == "Bearer sk-live-openai"
    assert anthropic_calls[0].get_header("X-api-key") == "sk-live-anthropic"
    assert anthropic_calls[0].full_url == "http://stub-anthropic/v1/messages"

    statuses = [(log.provider, log.status) for log in collector.logs]
    assert statuses == [
        ("openai", ModelCallStatus.RETRY),
        ("openai", ModelCallStatus.FAILED),
        ("anthropic", ModelCallStatus.SUCCESS),
    ]
    success = collector.logs[-1]
    assert success.input_tokens == 5
    assert success.output_tokens == 9
    assert success.provider_request_id == "msg-live"


def test_gateway_client_error_switches_provider_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """401 属客户端错误：openai 只打一次，立刻换下一家，不做指数退避。"""

    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        if "stub-openai" in request.full_url:
            raise urllib.error.HTTPError(
                request.full_url,
                401,
                "bad key",
                {},
                None,  # type: ignore[arg-type]
            )
        return StubResponse(anthropic_body())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    collector = AuditCollector()
    gateway = ModelGateway(live_settings(), audit_session=collector)

    result = gateway.complete(
        ModelRequest(messages=[ChatMessage(role="user", content="hello")]),
        operation="review.scoring",
    )

    assert result.provider == "anthropic"
    openai_logs = [log for log in collector.logs if log.provider == "openai"]
    assert len(openai_logs) == 1
    assert openai_logs[0].status is ModelCallStatus.FAILED
    assert openai_logs[0].attempt == 1


def test_gateway_exhausts_both_real_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        raise urllib.error.HTTPError(
            request.full_url,
            503,
            "down",
            {},
            None,  # type: ignore[arg-type]
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    collector = AuditCollector()
    gateway = ModelGateway(live_settings(ai_max_retries=0), audit_session=collector)

    with pytest.raises(ModelProviderError, match="All AI providers failed") as caught:
        gateway.complete(
            ModelRequest(messages=[ChatMessage(role="user", content="hello")]),
            operation="review.scoring",
        )

    assert caught.value.retryable is False
    assert caught.value.error_code == "AI_PROVIDER_UNAVAILABLE"
    assert [log.provider for log in collector.logs] == ["openai", "anthropic"]
    assert all(log.status is ModelCallStatus.FAILED for log in collector.logs)


def test_anthropic_provider_marks_server_error_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def urlopen(request: urllib.request.Request, timeout: float) -> StubResponse:
        raise urllib.error.HTTPError(
            request.full_url,
            500,
            "boom",
            {},
            None,  # type: ignore[arg-type]
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provider = AnthropicProvider(api_key="secret", base_url="http://stub", timeout_s=5)

    with pytest.raises(ModelProviderError) as caught:
        provider.complete(ModelRequest(messages=[ChatMessage(role="user", content="hello")]))

    assert caught.value.retryable is True
