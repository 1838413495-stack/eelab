"""请求级上下文：request_id。"""

from __future__ import annotations

from contextvars import ContextVar, Token

request_id_var: ContextVar[str] = ContextVar("request_id", default="")


def current_request_id() -> str:
    return request_id_var.get()


def set_request_id(value: str) -> Token[str]:
    return request_id_var.set(value)
