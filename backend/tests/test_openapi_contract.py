from __future__ import annotations

import json
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
EXPECTED_PATHS = {"/api/v1/meta", "/healthz", "/readyz"}


def test_openapi_exposes_only_base_contract_paths() -> None:
    assert set(create_app().openapi()["paths"]) == EXPECTED_PATHS


def test_committed_snapshot_matches_generated_spec() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    assert snapshot["paths"] == create_app().openapi()["paths"]


def test_envelope_schema_is_part_of_the_contract() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    envelope = next(schema for name, schema in schemas.items() if name.startswith("ApiResponse"))
    assert {"code", "message", "data", "request_id"} <= set(envelope["properties"])


def test_prod_keeps_openapi_but_hides_docs() -> None:
    app = create_app(Settings(_env_file=None, app_env="prod", cors_origins="https://eelab.test"))
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url == "/api/v1/openapi.json"
