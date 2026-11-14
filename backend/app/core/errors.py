"""统一错误码与异常处理器。

错误码命名规则见 docs/error-codes.md：``域_原因`` 大写蛇形。
业务模块私有码写在自己的 ``modules/<name>/errors.py``，不在此处集中定义。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from enum import StrEnum
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app.core.request_context import current_request_id

logger = logging.getLogger("eelab.errors")

VALIDATION_STATUS = 422


class ErrorCode(StrEnum):
    INTERNAL_ERROR = "COMMON_INTERNAL_ERROR"
    VALIDATION_ERROR = "COMMON_VALIDATION_ERROR"
    NOT_FOUND = "COMMON_NOT_FOUND"
    METHOD_NOT_ALLOWED = "COMMON_METHOD_NOT_ALLOWED"
    RATE_LIMITED = "COMMON_RATE_LIMITED"
    SERVICE_UNAVAILABLE = "COMMON_SERVICE_UNAVAILABLE"
    UNAUTHORIZED = "AUTH_UNAUTHORIZED"
    FORBIDDEN = "AUTH_FORBIDDEN"
    INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    SESSION_EXPIRED = "AUTH_SESSION_EXPIRED"
    AI_PROVIDER_UNAVAILABLE = "AI_PROVIDER_UNAVAILABLE"
    AI_PROVIDER_TIMEOUT = "AI_PROVIDER_TIMEOUT"
    AI_COST_LIMIT_EXCEEDED = "AI_COST_LIMIT_EXCEEDED"


ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.INTERNAL_ERROR: int(HTTPStatus.INTERNAL_SERVER_ERROR),
    ErrorCode.VALIDATION_ERROR: VALIDATION_STATUS,
    ErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ErrorCode.METHOD_NOT_ALLOWED: int(HTTPStatus.METHOD_NOT_ALLOWED),
    ErrorCode.RATE_LIMITED: int(HTTPStatus.TOO_MANY_REQUESTS),
    ErrorCode.SERVICE_UNAVAILABLE: int(HTTPStatus.SERVICE_UNAVAILABLE),
    ErrorCode.UNAUTHORIZED: int(HTTPStatus.UNAUTHORIZED),
    ErrorCode.FORBIDDEN: int(HTTPStatus.FORBIDDEN),
    ErrorCode.INVALID_CREDENTIALS: int(HTTPStatus.UNAUTHORIZED),
    ErrorCode.SESSION_EXPIRED: int(HTTPStatus.UNAUTHORIZED),
    ErrorCode.AI_PROVIDER_UNAVAILABLE: int(HTTPStatus.SERVICE_UNAVAILABLE),
    ErrorCode.AI_PROVIDER_TIMEOUT: int(HTTPStatus.SERVICE_UNAVAILABLE),
    ErrorCode.AI_COST_LIMIT_EXCEEDED: int(HTTPStatus.TOO_MANY_REQUESTS),
}

_HTTP_STATUS_TO_CODE: dict[int, ErrorCode] = {
    int(HTTPStatus.NOT_FOUND): ErrorCode.NOT_FOUND,
    int(HTTPStatus.METHOD_NOT_ALLOWED): ErrorCode.METHOD_NOT_ALLOWED,
    int(HTTPStatus.UNAUTHORIZED): ErrorCode.UNAUTHORIZED,
    int(HTTPStatus.FORBIDDEN): ErrorCode.FORBIDDEN,
}


class AppError(Exception):
    """业务异常基类：HTTP 状态表达类别，code 表达业务原因。"""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        *,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code if isinstance(code, str) else code.value
        self.message = message
        self.details = details
        self.headers = headers
        if status_code is not None:
            self.status_code = status_code
        elif isinstance(code, ErrorCode):
            self.status_code = ERROR_HTTP_STATUS[code]
        else:
            self.status_code = int(HTTPStatus.BAD_REQUEST)


def error_payload(
    request: Request,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "data": None,
        "details": details,
        "request_id": getattr(request.state, "request_id", current_request_id()),
    }


def error_response(
    request: Request,
    code: str,
    message: str,
    status_code: int,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_payload(request, code, message, details),
        headers=dict(headers) if headers else None,
    )


def _field_errors(entries: Sequence[Any]) -> list[dict[str, Any]]:
    return [
        {
            "field": ".".join(str(part) for part in entry.get("loc", ())),
            "message": str(entry.get("msg", "")),
            "type": str(entry.get("type", "")),
        }
        for entry in entries
    ]


async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return error_response(
        request,
        exc.code,
        exc.message,
        exc.status_code,
        exc.details,
        exc.headers,
    )


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_STATUS_TO_CODE.get(exc.status_code, ErrorCode.VALIDATION_ERROR)
    return error_response(
        request, code.value, str(exc.detail), exc.status_code, headers=exc.headers
    )


async def _request_validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return error_response(
        request,
        ErrorCode.VALIDATION_ERROR.value,
        "请求参数校验失败",
        VALIDATION_STATUS,
        {"fields": _field_errors(exc.errors())},
    )


async def _pydantic_validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
    return error_response(
        request,
        ErrorCode.VALIDATION_ERROR.value,
        "数据校验失败",
        VALIDATION_STATUS,
        {"fields": _field_errors(exc.errors(include_url=False))},
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "未处理异常",
        extra={"path": request.url.path, "method": request.method},
        exc_info=exc,
    )
    return error_response(
        request,
        ErrorCode.INTERNAL_ERROR.value,
        "服务内部错误",
        int(HTTPStatus.INTERNAL_SERVER_ERROR),
    )


type _Handler = Callable[[Request, Exception], Awaitable[Response] | Response]


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, cast(_Handler, _app_error_handler))
    app.add_exception_handler(StarletteHTTPException, cast(_Handler, _http_exception_handler))
    app.add_exception_handler(RequestValidationError, cast(_Handler, _request_validation_handler))
    app.add_exception_handler(ValidationError, cast(_Handler, _pydantic_validation_handler))
    app.add_exception_handler(Exception, cast(_Handler, _unhandled_exception_handler))
