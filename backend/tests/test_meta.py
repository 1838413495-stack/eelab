from __future__ import annotations

EXPECTED_MODULES = {
    "auth": "/auth",
    "users": "/users",
    "teaching": "/teaching",
    "experiments": "/experiments",
    "reports": "/reports",
    "ai_review": "/ai-reviews",
    "review": "/reviews",
    "grades": "/grades",
    # 横切模块：课件材料、成绩导出、AI 证据三处的 file_id 都指向它，注册顺序在最后。
    "files": "/files",
    "audit": "/operation-logs",
}


def test_meta_returns_envelope_and_module_registry(client) -> None:
    response = client.get("/api/v1/meta")
    assert response.status_code == 200

    body = response.json()
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["code"] == "OK"
    assert body["message"] == "success"
    assert body["request_id"]

    data = body["data"]
    assert data["app"] == "eelab-backend"
    assert data["env"] == "test"
    assert data["api_prefix"] == "/api/v1"
    assert {item["name"]: item["prefix"] for item in data["modules"]} == EXPECTED_MODULES


def test_meta_descriptions_reference_owning_issue(client) -> None:
    modules = client.get("/api/v1/meta").json()["data"]["modules"]
    assert all("#" in item["description"] for item in modules)
