"""API-020 / API-021: one error envelope for every failure."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.errors import AppError, register_exception_handlers
from app.db.session import engine


def make_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/items/{item_id}")
    def get_item(item_id: int):
        return {"id": item_id}

    @app.get("/conflict")
    def conflict():
        raise AppError(409, "duplicate_thing", "That already exists.")

    @app.get("/forbidden")
    def forbidden():
        raise HTTPException(status_code=403, detail="No access.")

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    return app


def test_app_error_uses_envelope():
    response = TestClient(make_app()).get("/conflict")
    assert response.status_code == 409
    assert response.json() == {"code": "duplicate_thing", "message": "That already exists.", "details": []}


def test_http_exception_and_unknown_route_use_envelope():
    client = TestClient(make_app())
    assert client.get("/forbidden").json()["code"] == "forbidden"
    missing = client.get("/missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


def test_validation_error_has_field_details():
    response = TestClient(make_app()).get("/items/abc")
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["details"][0]["field"] == "path.item_id"


def test_database_errors_do_not_carry_bound_values():
    """SEC-074: what `logger.exception` would write for a failed statement."""
    with pytest.raises(DBAPIError) as exc:
        with engine.connect() as connection:
            connection.execute(text("SELECT CAST(:value AS integer)"), {"value": "hunter2-secret"})
    assert "parameters hidden" in str(exc.value)


def test_unexpected_error_does_not_leak_internals():
    response = TestClient(make_app(), raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "secret internal detail" not in response.text
