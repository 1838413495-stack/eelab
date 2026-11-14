from __future__ import annotations

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.queue import _safe_url, check_broker
from app.main import create_app


def test_healthz_reports_version(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_app_factory_registers_db_and_queue_checks() -> None:
    assert set(create_app().state.readiness_checks) == {"db", "queue"}


def test_readyz_all_checks_pass(app, client) -> None:
    app.state.readiness_checks = {"db": lambda: None, "redis": lambda: None}
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"db": "ok", "redis": "ok"},
    }


def test_readyz_degrades_when_check_fails(app, client) -> None:
    def broken() -> None:
        raise ConnectionError("数据库不可达")

    app.state.readiness_checks = {"db": broken}
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "checks": {"db": "failed"}}


class _UnreachableRedis:
    def __init__(self) -> None:
        self.closed = False

    def ping(self) -> bool:
        raise RedisConnectionError("broker 拒绝连接")

    def close(self) -> None:
        self.closed = True


def test_readyz_degrades_when_broker_is_down(app, client, monkeypatch: pytest.MonkeyPatch) -> None:
    """探针只认 broker 的可达性：连不上就把实例摘出轮转，同时仍释放连接。"""
    connections: list[_UnreachableRedis] = []

    def from_url(url: str, **_: object) -> _UnreachableRedis:
        client_stub = _UnreachableRedis()
        connections.append(client_stub)
        return client_stub

    monkeypatch.setattr("app.core.queue.from_url", from_url)
    app.state.readiness_checks = {"queue": check_broker}

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "checks": {"queue": "failed"}}
    assert [stub.closed for stub in connections] == [True]


def test_broker_url_logs_without_password() -> None:
    assert _safe_url("redis://user:change-me-secret@redis:6379/1") == "redis://***@redis:6379/1"
    assert _safe_url("redis://127.0.0.1:6379/1") == "redis://127.0.0.1:6379/1"
