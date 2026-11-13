"""请求上下文与访问日志中间件（纯 ASGI 实现，不缓冲流式响应，兼容 SSE）。"""

from __future__ import annotations

import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_context import request_id_var, set_request_id

logger = logging.getLogger("eelab.access")

REQUEST_ID_HEADER = "X-Request-ID"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = MutableHeaders(scope=scope).get(REQUEST_ID_HEADER) or uuid4().hex
        token = set_request_id(request_id)

        status_code = 500
        started = perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            logger.info(
                "请求完成",
                extra={
                    "method": scope.get("method", ""),
                    "path": scope.get("path", ""),
                    "status": status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                    "client": _client_ip(scope),
                },
            )
            request_id_var.reset(token)


def _client_ip(scope: Scope) -> str:
    client = scope.get("client")
    return client[0] if client else ""
