from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.ai import ChatMessage, ModelProviderError, ModelRequest, ModelResponse, Usage
from app.core.ai_gateway import ModelGateway
from app.core.config import Settings
from app.db.ai_audit import AiModelCallLog, ModelCallStatus


class AuditCollector:
    def __init__(self) -> None:
        self.logs: list[AiModelCallLog] = []

    def add(self, log: AiModelCallLog) -> None:
        self.logs.append(log)


class StubProvider:
    def __init__(self, name: str, responses: list[ModelResponse | Exception]) -> None:
        self.name = name
        self._responses = iter(responses)

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = next(self._responses)
        if isinstance(response, Exception):
            raise response
        assert request.model == "test-model"
        return response


def request() -> ModelRequest:
    return ModelRequest(messages=[ChatMessage(role="user", content="private report text")])


def response(provider: str) -> ModelResponse:
    return ModelResponse(
        provider=provider,
        model="test-model",
        content="answer",
        usage=Usage(input_tokens=100, output_tokens=50),
        request_id="provider-request-id",
    )


def test_gateway_retries_then_falls_back_without_changing_request() -> None:
    settings = Settings(
        _env_file=None,
        ai_default_provider="primary",
        ai_default_model="test-model",
        ai_fallback_providers=["fallback"],
        ai_max_retries=1,
        ai_retry_backoff_s=0,
    )
    providers = {
        "primary": StubProvider(
            "primary",
            [ModelProviderError("temporary"), ModelProviderError("still unavailable")],
        ),
        "fallback": StubProvider("fallback", [response("fallback")]),
    }
    gateway = ModelGateway(settings, provider_factory=providers.__getitem__, sleep=lambda _: None)

    result = gateway.complete(request(), operation="review.extract")

    assert result.provider == "fallback"


def test_gateway_records_success_cost_without_prompt_body() -> None:
    settings = Settings(
        _env_file=None,
        ai_default_provider="primary",
        ai_default_model="test-model",
        ai_input_cost_per_million_tokens=2,
        ai_output_cost_per_million_tokens=4,
    )
    collector = AuditCollector()
    gateway = ModelGateway(
        settings,
        provider_factory=lambda _: StubProvider("primary", [response("primary")]),
        audit_session=collector,
    )
    result = gateway.complete(request(), operation="review.extract", actor_user_id=7)
    log = collector.logs[0]

    assert result.content == "answer"
    assert log.status is ModelCallStatus.SUCCESS
    assert log.actor_user_id == 7
    assert log.input_tokens == 100
    assert log.output_tokens == 50
    assert log.estimated_cost == Decimal("0.000400")
    assert log.request_hash != "private report text"
    assert log.error_message is None


def test_gateway_raises_when_all_providers_fail() -> None:
    settings = Settings(
        _env_file=None,
        ai_default_provider="primary",
        ai_fallback_providers=[],
        ai_max_retries=0,
    )
    gateway = ModelGateway(
        settings,
        provider_factory=lambda _: StubProvider(
            "primary", [ModelProviderError("invalid", retryable=False)]
        ),
    )

    with pytest.raises(ModelProviderError, match="All AI providers failed"):
        gateway.complete(request(), operation="review.extract")
