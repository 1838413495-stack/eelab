from __future__ import annotations


def test_healthz_reports_version(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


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
