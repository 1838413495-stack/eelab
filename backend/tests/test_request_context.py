from __future__ import annotations


def test_generated_request_id_matches_header_and_body(client) -> None:
    response = client.get("/api/v1/meta")
    header = response.headers["x-request-id"]
    assert len(header) == 32
    assert response.json()["request_id"] == header


def test_incoming_request_id_is_preserved(client) -> None:
    response = client.get("/api/v1/meta", headers={"X-Request-ID": "trace-abc-123"})
    assert response.headers["x-request-id"] == "trace-abc-123"
    assert response.json()["request_id"] == "trace-abc-123"


def test_error_response_carries_request_id(client) -> None:
    response = client.get("/api/v1/nope", headers={"X-Request-ID": "trace-err-1"})
    assert response.json()["request_id"] == "trace-err-1"
