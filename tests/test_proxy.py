"""The API behind the frontend's same-origin proxy."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from tests.conftest import TEST_PASSWORD


def test_api_responses_are_never_cached(client, csrf, make_user):
    make_user()
    body = {"email": "emp@example.com", "password": TEST_PASSWORD}
    responses = [
        client.post("/api/v1/auth/login", json=body, headers=csrf),
        client.get("/api/v1/auth/me"),
        client.post("/api/v1/auth/refresh", headers=csrf),
        client.post("/api/v1/auth/logout"),  # a CSRF rejection
    ]
    assert [r.status_code for r in responses] == [200, 200, 200, 403]
    assert all(r.headers["cache-control"] == "no-store" for r in responses)


def test_cookies_are_host_only(client, csrf, make_user):
    """No Domain, so a proxied response binds them to the frontend's host."""
    make_user()
    body = {"email": "emp@example.com", "password": TEST_PASSWORD}
    response = client.post("/api/v1/auth/login", json=body, headers=csrf)
    assert all("domain=" not in c.lower() for c in response.headers.get_list("set-cookie"))


SECRET = "s" * 40
LOGIN = "/api/v1/auth/login"


def attempt(client, csrf, password, **extra):
    body = {"email": "emp@example.com", "password": password}
    return client.post(LOGIN, json=body, headers={**csrf, **extra}).status_code


def via_proxy(ip, secret=SECRET):
    return {"X-Proxy-Secret": secret, "X-Client-IP": ip}


def test_the_rate_limit_separates_visitors_behind_the_proxy(client, csrf, make_user, monkeypatch):
    """Someone else's failures must not lock a user out."""
    monkeypatch.setattr(settings, "PROXY_SHARED_SECRET", SECRET)
    make_user()
    for _ in range(5):
        assert attempt(client, csrf, "wrong", **via_proxy("203.0.113.1")) == 401
    assert attempt(client, csrf, TEST_PASSWORD, **via_proxy("203.0.113.1")) == 429
    assert attempt(client, csrf, TEST_PASSWORD, **via_proxy("203.0.113.2")) == 200


@pytest.mark.parametrize("configured,sent", [(SECRET, "wrong" * 8), (SECRET, ""), (None, "")])
def test_a_forged_client_address_is_ignored(client, csrf, make_user, monkeypatch, configured, sent):
    """Changing the header on each attempt must not get past the limit."""
    monkeypatch.setattr(settings, "PROXY_SHARED_SECRET", configured)
    make_user()
    for index in range(5):
        assert attempt(client, csrf, "wrong", **via_proxy(f"203.0.113.{index}", sent)) == 401
    assert attempt(client, csrf, TEST_PASSWORD, **via_proxy("203.0.113.99", sent)) == 429


def test_a_short_proxy_secret_is_refused():
    with pytest.raises(ValidationError):
        Settings(DB_PASSWORD="x", JWT_SECRET_KEY="k" * 40, PROXY_SHARED_SECRET="short")
