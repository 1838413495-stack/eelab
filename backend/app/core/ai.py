"""统一模型调用适配层的公共协议。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

type ContentBlock = dict[str, object]
type ChatContent = str | list[ContentBlock]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str
    content: ChatContent


@dataclass(frozen=True, slots=True)
class ModelRequest:
    messages: Sequence[ChatMessage]
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class ModelResponse:
    provider: str
    model: str
    content: str
    usage: Usage
    finish_reason: str | None = None
    request_id: str | None = None


class ModelProviderError(Exception):
    """供应商调用失败，调用层可据此重试或切换降级供应商。"""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        error_code: str = "AI_PROVIDER_UNAVAILABLE",
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.error_code = error_code


class ModelProvider(Protocol):
    name: str

    def complete(self, request: ModelRequest) -> ModelResponse: ...


class ModelProviderFactory(Protocol):
    def __call__(self, provider: str) -> ModelProvider: ...
