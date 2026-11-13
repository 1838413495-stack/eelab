from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app


def build(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_defaults_are_local_friendly() -> None:
    settings = build()
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.db_pool_size == 10
    assert settings.db_max_overflow == 20
    assert settings.log_json is False


def test_dev_and_test_enable_docs_prod_does_not() -> None:
    assert build(app_env="dev").docs_enabled is True
    assert build(app_env="test").docs_enabled is True

    prod = build(app_env="prod", cors_origins="https://eelab.test")
    assert prod.is_prod is True
    assert prod.docs_enabled is False


def test_cors_origins_accept_comma_separated_env(monkeypatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://eelab.test, http://localhost:5173 ")
    assert Settings().cors_origins == ["https://eelab.test", "http://localhost:5173"]


def test_prod_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="通配 CORS"):
        build(app_env="prod", cors_origins="*")


def test_preflight_echoes_configured_origin_and_exposes_request_id() -> None:
    app = create_app(build(cors_origins="https://portal.test"))
    with TestClient(app) as client:
        preflight = client.options(
            "/api/v1/meta",
            headers={
                "Origin": "https://portal.test",
                "Access-Control-Request-Method": "GET",
            },
        )
        actual = client.get("/api/v1/meta", headers={"Origin": "https://portal.test"})

    assert preflight.headers["access-control-allow-origin"] == "https://portal.test"
    assert "X-Request-ID" in actual.headers["access-control-expose-headers"]
