from __future__ import annotations

from fastapi import Depends
from fastapi.testclient import TestClient

from app.core.response import (
    MAX_PAGE_SIZE,
    ApiResponse,
    PageData,
    PageParams,
    get_page_params,
    ok,
    page_of,
)
from app.main import create_app


def test_ok_defaults() -> None:
    body = ok({"id": 1})
    assert body.code == "OK"
    assert body.message == "success"
    assert body.data == {"id": 1}
    assert body.request_id == ""


def test_ok_custom_message() -> None:
    assert ok(None, message="已接受").message == "已接受"


def test_page_of_shape() -> None:
    body = page_of([1, 2], 42, PageParams(page=3, page_size=2))
    assert body.data is not None
    assert body.data.model_dump() == {
        "items": [1, 2],
        "total": 42,
        "page": 3,
        "page_size": 2,
    }


def test_page_params_offset_and_limit() -> None:
    params = PageParams(page=4, page_size=20)
    assert params.offset == 60
    assert params.limit == 20


def test_max_page_size_is_100() -> None:
    assert MAX_PAGE_SIZE == 100


def _paginated_app():
    app = create_app()

    @app.get("/api/v1/probe/items", response_model=ApiResponse[PageData[int]])
    def probe_items(params: PageParams = Depends(get_page_params)) -> ApiResponse[PageData[int]]:
        return page_of([1, 2], 42, params)

    return app


def test_list_endpoint_defaults_to_first_page() -> None:
    with TestClient(_paginated_app()) as client:
        body = client.get("/api/v1/probe/items").json()

    assert body["data"] == {"items": [1, 2], "total": 42, "page": 1, "page_size": 20}


def test_list_endpoint_honours_requested_page() -> None:
    with TestClient(_paginated_app()) as client:
        body = client.get("/api/v1/probe/items", params={"page": 3, "page_size": 5}).json()

    assert body["data"] == {"items": [1, 2], "total": 42, "page": 3, "page_size": 5}


def test_page_size_above_max_is_rejected() -> None:
    with TestClient(_paginated_app()) as client:
        response = client.get("/api/v1/probe/items", params={"page_size": MAX_PAGE_SIZE + 1})

    assert response.status_code == 422
    assert response.json()["code"] == "COMMON_VALIDATION_ERROR"
