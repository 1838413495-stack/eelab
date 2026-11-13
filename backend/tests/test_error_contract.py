from __future__ import annotations

from fastapi import Query
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorCode
from app.core.response import ApiResponse, ok
from app.main import create_app

ENVELOPE_KEYS = {"code", "message", "data", "details", "request_id"}


def _app_with_probe():
    app = create_app()

    @app.get("/api/v1/probe", response_model=ApiResponse[dict[str, int]])
    def probe(page_size: int = Query(10, le=5)) -> ApiResponse[dict[str, int]]:
        return ok({"page_size": page_size})

    @app.get("/api/v1/probe/missing", response_model=ApiResponse[dict[str, int]])
    def probe_missing() -> ApiResponse[dict[str, int]]:
        raise AppError(ErrorCode.NOT_FOUND, "报告不存在", details={"report_id": 12})

    @app.get("/api/v1/probe/conflict", response_model=ApiResponse[dict[str, int]])
    def probe_conflict() -> ApiResponse[dict[str, int]]:
        raise AppError("REPORT_STATE_INVALID", "报告当前状态不允许提交", status_code=409)

    @app.get("/api/v1/probe/crash", response_model=ApiResponse[dict[str, int]])
    def probe_crash() -> ApiResponse[dict[str, int]]:
        raise RuntimeError("内部实现细节不应出现在响应中")

    return app


def test_unknown_route_returns_not_found_envelope(client) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["code"] == "COMMON_NOT_FOUND"
    assert body["data"] is None
    assert body["details"] is None


def test_query_validation_returns_field_details() -> None:
    with TestClient(_app_with_probe()) as client:
        response = client.get("/api/v1/probe", params={"page_size": 99})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "COMMON_VALIDATION_ERROR"
    field = body["details"]["fields"][0]
    assert field["field"] == "query.page_size"
    assert field["type"] == "less_than_equal"


def test_app_error_uses_error_code_http_mapping() -> None:
    with TestClient(_app_with_probe()) as client:
        response = client.get("/api/v1/probe/missing")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "COMMON_NOT_FOUND"
    assert body["details"] == {"report_id": 12}


def test_module_owned_error_code_carries_its_own_status() -> None:
    with TestClient(_app_with_probe()) as client:
        response = client.get("/api/v1/probe/conflict")

    assert response.status_code == 409
    assert response.json()["code"] == "REPORT_STATE_INVALID"


def test_unhandled_error_returns_generic_envelope_without_leaks() -> None:
    with TestClient(_app_with_probe(), raise_server_exceptions=False) as client:
        response = client.get("/api/v1/probe/crash")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "COMMON_INTERNAL_ERROR"
    assert body["message"] == "服务内部错误"
    text = response.text
    assert "RuntimeError" not in text
    assert "Traceback" not in text
