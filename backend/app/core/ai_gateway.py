"""模型调用编排：重试、降级、成本估算与调用审计。"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Protocol

from app.core.ai import ModelProvider, ModelProviderError, ModelRequest, ModelResponse
from app.core.ai_providers import build_provider
from app.core.config import Settings, get_settings
from app.core.errors import ErrorCode
from app.core.request_context import current_request_id
from app.db.ai_audit import AiModelCallLog, ModelCallStatus

logger = logging.getLogger("eelab.ai")


class AuditSink(Protocol):
    def add(self, instance: AiModelCallLog) -> None: ...


class ModelGateway:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        provider_factory: Callable[[str], ModelProvider] | None = None,
        audit_session: AuditSink | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self._provider_factory = provider_factory or (
            lambda provider: build_provider(provider, self.settings)
        )
        self._audit_session = audit_session
        self._sleep = sleep

    def complete(
        self,
        request: ModelRequest,
        *,
        operation: str,
        actor_user_id: int | None = None,
        validator: Callable[[str], Any] | None = None,
    ) -> ModelResponse:
        providers = self._provider_names()
        request_hash = _request_hash(request)
        last_error: ModelProviderError | None = None

        for provider_name in providers:
            try:
                provider = self._provider_factory(provider_name)
            except ModelProviderError as exc:
                last_error = exc
                self._record_failure(
                    provider=provider_name,
                    model=request.model or self.settings.ai_default_model,
                    operation=operation,
                    request_hash=request_hash,
                    attempt=1,
                    error=exc,
                    actor_user_id=actor_user_id,
                )
                continue

            for attempt in range(1, self.settings.ai_max_retries + 2):
                started = time.monotonic()
                try:
                    response = provider.complete(self._with_default_model(request))
                except ModelProviderError as exc:
                    last_error = exc
                    retrying = exc.retryable and attempt <= self.settings.ai_max_retries
                    self._record_failure(
                        provider=provider_name,
                        model=request.model or self.settings.ai_default_model,
                        operation=operation,
                        request_hash=request_hash,
                        attempt=attempt,
                        error=exc,
                        actor_user_id=actor_user_id,
                        status=ModelCallStatus.RETRY if retrying else ModelCallStatus.FAILED,
                        latency_ms=_elapsed_ms(started),
                    )
                    if retrying:
                        self._sleep(self.settings.ai_retry_backoff_s * (2 ** (attempt - 1)))
                        continue
                    break
                else:
                    if validator is not None:
                        try:
                            validator(response.content)
                        except Exception as exc:
                            last_error = ModelProviderError(
                                f"AI_STRUCTURED_OUTPUT_INVALID: {exc}",
                                retryable=True,
                                error_code="AI_STRUCTURED_OUTPUT_INVALID",
                            )
                            retrying = attempt <= self.settings.ai_max_retries
                            self._record_failure(
                                provider=provider_name,
                                model=response.model,
                                operation=operation,
                                request_hash=request_hash,
                                attempt=attempt,
                                error=last_error,
                                actor_user_id=actor_user_id,
                                status=ModelCallStatus.RETRY
                                if retrying
                                else ModelCallStatus.FAILED,
                                latency_ms=_elapsed_ms(started),
                            )
                            if retrying:
                                self._sleep(self.settings.ai_retry_backoff_s * (2 ** (attempt - 1)))
                                continue
                            break
                    self._record_success(
                        response=response,
                        operation=operation,
                        request_hash=request_hash,
                        attempt=attempt,
                        actor_user_id=actor_user_id,
                        latency_ms=_elapsed_ms(started),
                    )
                    return response

        if last_error is None:
            raise ModelProviderError(ErrorCode.AI_PROVIDER_UNAVAILABLE.value, retryable=False)
        raise ModelProviderError(
            f"{last_error.error_code}: All AI providers failed: {last_error}",
            retryable=False,
            error_code=last_error.error_code,
        ) from last_error

    def _provider_names(self) -> list[str]:
        return list(
            dict.fromkeys([self.settings.ai_default_provider, *self.settings.ai_fallback_providers])
        )

    def _with_default_model(self, request: ModelRequest) -> ModelRequest:
        if request.model is not None:
            return request
        return ModelRequest(
            messages=request.messages,
            model=self.settings.ai_default_model,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )

    def _record_success(
        self,
        *,
        response: ModelResponse,
        operation: str,
        request_hash: str,
        attempt: int,
        actor_user_id: int | None,
        latency_ms: int,
    ) -> None:
        self._add_log(
            AiModelCallLog(
                provider=response.provider,
                model=response.model,
                operation=operation,
                status=ModelCallStatus.SUCCESS,
                attempt=attempt,
                latency_ms=latency_ms,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                estimated_cost=self._estimate_cost(response),
                request_hash=request_hash,
                request_id=current_request_id() or None,
                provider_request_id=response.request_id,
                response_chars=len(response.content),
                actor_user_id=actor_user_id,
            )
        )

    def _record_failure(
        self,
        *,
        provider: str,
        model: str,
        operation: str,
        request_hash: str,
        attempt: int,
        error: ModelProviderError,
        actor_user_id: int | None,
        status: ModelCallStatus = ModelCallStatus.FAILED,
        latency_ms: int = 0,
    ) -> None:
        self._add_log(
            AiModelCallLog(
                provider=provider,
                model=model,
                operation=operation,
                status=status,
                attempt=attempt,
                latency_ms=latency_ms,
                request_hash=request_hash,
                request_id=current_request_id() or None,
                error_message=str(error)[:2000],
                actor_user_id=actor_user_id,
            )
        )
        logger.warning(
            "AI model call failed",
            extra={"provider": provider, "operation": operation, "attempt": attempt},
        )

    def _add_log(self, log: AiModelCallLog) -> None:
        if self._audit_session is not None:
            self._audit_session.add(log)

    def _estimate_cost(self, response: ModelResponse) -> Decimal:
        input_rate = Decimal(str(self.settings.ai_input_cost_per_million_tokens))
        output_rate = Decimal(str(self.settings.ai_output_cost_per_million_tokens))
        return (
            Decimal(response.usage.input_tokens) * input_rate
            + Decimal(response.usage.output_tokens) * output_rate
        ) / Decimal(1_000_000)


def _request_hash(request: ModelRequest) -> str:
    payload: dict[str, Any] = {
        "messages": [
            {
                "role": message.role,
                "content": message.content,
            }
            for message in request.messages
        ],
        "model": request.model,
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.monotonic() - started) * 1000))
