"""NFR-095: invalid or missing configuration fails fast with a readable message."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, load_settings

VALID = {
    "DB_PASSWORD": "pw",
    "JWT_SECRET_KEY": "x" * 40,
}


def build(**overrides) -> Settings:
    return Settings(_env_file=None, **{**VALID, **overrides})


def test_valid_settings_and_defaults():
    s = build()
    assert s.ACCESS_TOKEN_EXPIRE_MINUTES == 15
    assert s.REFRESH_TOKEN_EXPIRE_DAYS == 7
    assert s.INVITATION_EXPIRE_HOURS == 72
    assert s.BUSINESS_TIMEZONE == "Asia/Kolkata"
    assert s.cors_origins == ["http://localhost:3000"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"JWT_SECRET_KEY": "short"},
        {"CORS_ALLOWED_ORIGINS": "*"},
        {"BUSINESS_TIMEZONE": "Not/AZone"},
        {"ACCESS_TOKEN_EXPIRE_MINUTES": 0},
        {"COOKIE_SAMESITE": "none", "COOKIE_SECURE": False},
        {"ENVIRONMENT": "production", "COOKIE_SECURE": False},
    ],
)
def test_invalid_settings_are_rejected(overrides):
    with pytest.raises(ValidationError):
        build(**overrides)


def test_load_settings_exits_with_readable_message_and_no_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "short-secret-value")
    monkeypatch.setenv("DB_PASSWORD", "pw")
    monkeypatch.chdir("/")  # make sure no .env file is picked up
    with pytest.raises(SystemExit) as exc:
        load_settings()
    message = str(exc.value)
    assert "JWT_SECRET_KEY" in message
    assert "short-secret-value" not in message


def test_blank_env_values_fall_back_to_the_defaults(monkeypatch):
    """A copy of .env.example with the optional keys left blank must still start."""
    for key in ("ENVIRONMENT", "DB_PORT", "COOKIE_SECURE", "CORS_ALLOWED_ORIGINS"):
        monkeypatch.setenv(key, "")
    s = build()
    assert (s.ENVIRONMENT, s.DB_PORT, s.COOKIE_SECURE) == ("development", 5432, True)


@pytest.mark.parametrize("environment,status", [("production", 404), ("development", 200)])
def test_api_docs_are_off_in_production(environment, status):
    """D-24. The app is built at import time, so each case runs in a fresh interpreter."""
    code = (
        "from fastapi.testclient import TestClient; from app.main import app; c = TestClient(app); "
        "print([c.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')])"
    )
    env = {**os.environ, "ENVIRONMENT": environment, "COOKIE_SECURE": "true"}
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True,
        cwd=Path(__file__).resolve().parent.parent,
    )
    assert result.stdout.strip() == str([status] * 3), result.stderr
