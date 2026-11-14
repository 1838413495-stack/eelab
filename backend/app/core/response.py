"""统一响应结构。

除以下三类接口外，所有 JSON 响应都使用 ApiResponse 信封：
- 204 No Content（无响应体）
- 文件与二进制流下载
- SSE 事件流
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field, PlainSerializer

from app.core.request_context import current_request_id

SUCCESS_CODE = "OK"
SUCCESS_MESSAGE = "success"

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 20


def utc_millis_text(value: datetime) -> str:
    """接口规范第 5 节：ISO 8601 UTC、毫秒精度、以 ``Z`` 结尾。

    pydantic 默认按微秒位数省略尾零（``...17Z`` / ``...17.500000Z``），不满足固定宽度。
    响应体外还有 ``AppError.details``——它走 ``json.dumps`` 而不是 pydantic 序列化，
    装时间时调用同一个函数，两处才不会出现两种写法。
    """
    stamp = value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.")
    return f"{stamp}{value.microsecond // 1000:03d}Z"


UtcDatetime = Annotated[
    datetime, PlainSerializer(utc_millis_text, return_type=str, when_used="json")
]


class ApiResponse[T](BaseModel):
    code: str = SUCCESS_CODE
    message: str = SUCCESS_MESSAGE
    data: T | None = None
    request_id: str = Field(default_factory=current_request_id)


class PageData[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class PageParams(BaseModel):
    """列表接口通用分页参数，供各模块 service 层消费。"""

    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


def get_page_params(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE, description="每页条数"),
) -> PageParams:
    return PageParams(page=page, page_size=page_size)


def ok[T](data: T | None = None, message: str = SUCCESS_MESSAGE) -> ApiResponse[T]:
    return ApiResponse(data=data, message=message)


def page_of[T](items: list[T], total: int, params: PageParams) -> ApiResponse[PageData[T]]:
    return ApiResponse(
        data=PageData(items=items, total=total, page=params.page, page_size=params.page_size)
    )
