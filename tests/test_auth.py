from datetime import UTC, datetime, timedelta

import pytest
from argon2 import PasswordHasher

from app.core import security
from app.core.config import settings
from app.core.cookies import ACCESS_COOKIE, REFRESH_COOKIE
from app.main import app
from tests.conftest import TEST_PASSWORD

LOGIN = "/api/v1/auth/login"


def login(client, csrf, email="emp@example.com", password=TEST_PASSWORD):
    return client.post(LOGIN, json={"email": email, "password": password}, headers=csrf)


def set_cookies(response):
    return response.headers.get_list("set-cookie")


def test_ac001_no_signup_route():
    paths = set(app.openapi()["paths"])
    assert not any("signup" in p or "register" in p for p in paths)
    assert "/api/v1/auth/login" in paths


def test_ac005_login_sets_both_cookies(client, csrf, make_user):
    make_user()
    response = login(client, csrf, " Emp@Example.com ")
    assert response.status_code == 200
    assert set(response.json()) == {"id", "name", "email", "role"}
    access = next(c for c in set_cookies(response) if c.startswith(f"{ACCESS_COOKIE}="))
    refresh = next(c for c in set_cookies(response) if c.startswith(f"{REFRESH_COOKIE}="))
    for cookie in (access, refresh):
        assert "HttpOnly" in cookie
        assert "Secure" in cookie
        assert "SameSite=lax" in cookie
    assert "Path=/;" in access + ";" and "Path=/api" not in access
    assert "Max-Age=900" in access
    assert "Path=/api/v1/auth" in refresh
    assert f"Max-Age={7 * 24 * 3600}" in refresh


def test_ac005_secure_flag_follows_settings(client, csrf, make_user, monkeypatch):
    make_user()
    monkeypatch.setattr(settings, "COOKIE_SECURE", False)
    response = login(client, csrf)
    assert all("Secure" not in c for c in set_cookies(response))


def test_login_generic_errors(client, csrf, make_user):
    make_user()
    make_user("off@example.com", active=False)
    make_user("pending@example.com", password=None)
    attempts = [
        ("nobody@example.com", TEST_PASSWORD),
        ("emp@example.com", "wrong-password-1"),
        ("off@example.com", TEST_PASSWORD),
        ("pending@example.com", TEST_PASSWORD),
    ]
    responses = [login(client, csrf, e, p) for e, p in attempts]
    for r in responses:
        assert r.status_code == 401
        assert r.json() == responses[0].json()
        assert not set_cookies(r)


def test_ac009_hash_is_argon2id(make_user):
    user = make_user()
    assert user.password_hash.startswith("$argon2id$")
    assert PasswordHasher().verify(user.password_hash, TEST_PASSWORD)


def test_me_requires_login(client, csrf, make_user):
    make_user()
    assert client.get("/api/v1/auth/me").status_code == 401
    login(client, csrf)
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["email"] == "emp@example.com"


def test_ac006_expired_tokens_rejected(client, csrf, make_user):
    user = make_user()
    old = datetime.now(UTC) - timedelta(days=8)
    client.cookies.set(ACCESS_COOKIE, security.create_access_token(user, now=datetime.now(UTC) - timedelta(minutes=16)), path="/")
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()
    client.cookies.set(REFRESH_COOKIE, security.create_refresh_token(user, now=old), path="/api/v1/auth")
    r = client.post("/api/v1/auth/refresh", headers=csrf)
    assert r.status_code == 401
    assert len(set_cookies(r)) == 2  # both cleared


def test_token_type_confusion_rejected(client, make_user):
    user = make_user()
    client.cookies.set(ACCESS_COOKIE, security.create_refresh_token(user), path="/")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_ac007_token_version_bump_kills_both_tokens(client, csrf, make_user, db):
    user = make_user()
    login(client, csrf)
    user.token_version += 1
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/refresh", headers=csrf).status_code == 401


def test_ac008_deactivated_user(client, csrf, make_user, db):
    user = make_user()
    login(client, csrf)
    user.is_active = False
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/refresh", headers=csrf).status_code == 401
    client.cookies.clear()
    assert login(client, csrf).status_code == 401


def test_refresh_rotates_and_old_token_still_works(client, csrf, make_user):
    make_user()
    first = login(client, csrf)
    old_refresh = client.cookies.get(REFRESH_COOKIE, path="/api/v1/auth")
    r = client.post("/api/v1/auth/refresh", headers=csrf)
    assert r.status_code == 200
    new_refresh = client.cookies.get(REFRESH_COOKIE, path="/api/v1/auth")
    assert new_refresh and new_refresh != old_refresh
    assert any(c.startswith(f"{ACCESS_COOKIE}=") for c in set_cookies(r))
    # No reuse detection (OQ-44): the old refresh token is still accepted until it expires.
    client.cookies.set(REFRESH_COOKIE, old_refresh, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh", headers=csrf).status_code == 200


def test_refresh_without_cookie(client, csrf):
    r = client.post("/api/v1/auth/refresh", headers=csrf)
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"


def test_logout_increments_version_and_clears_cookies(client, csrf, make_user, db):
    user = make_user()
    login(client, csrf)
    before = user.token_version
    old_access = client.cookies.get(ACCESS_COOKIE)
    r = client.post("/api/v1/auth/logout", headers=csrf)
    assert r.status_code == 204
    db.refresh(user)
    assert user.token_version == before + 1
    assert len(set_cookies(r)) == 2 and all("Max-Age=0" in c for c in set_cookies(r))
    client.cookies.set(ACCESS_COOKIE, old_access, path="/")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_works_with_expired_access_token(client, csrf, make_user, db):
    user = make_user()
    client.cookies.set(ACCESS_COOKIE, security.create_access_token(user, now=datetime.now(UTC) - timedelta(hours=1)), path="/")
    client.cookies.set(REFRESH_COOKIE, security.create_refresh_token(user), path="/api/v1/auth")
    assert client.post("/api/v1/auth/logout", headers=csrf).status_code == 204
    db.refresh(user)
    assert user.token_version == 1


def test_logout_without_session_is_401(client, csrf):
    assert client.post("/api/v1/auth/logout", headers=csrf).status_code == 401


def test_ac010_csrf_on_login(client, csrf, make_user):
    make_user()
    body = {"email": "emp@example.com", "password": TEST_PASSWORD}
    r = client.post(LOGIN, json=body, headers={"Origin": csrf["Origin"]})
    assert r.status_code == 403 and r.json()["code"] == "csrf_rejected"
    r = client.post(LOGIN, json=body, headers={"X-CSRF-Intent": "1", "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post(LOGIN, json=body, headers={"X-CSRF-Intent": "1"})
    assert r.status_code == 403
    assert client.post(LOGIN, json=body, headers=csrf).status_code == 200


def test_ac010_csrf_on_logout(client, csrf, make_user):
    make_user()
    login(client, csrf)
    assert client.post("/api/v1/auth/logout", headers={"Origin": csrf["Origin"]}).status_code == 403
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Intent": "1", "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/v1/auth/logout", headers=csrf).status_code == 204


def test_ac010_cors_allows_only_configured_origins(client, csrf):
    def preflight(origin):
        return client.options(LOGIN, headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-intent,content-type",
        })

    refused = preflight("https://evil.example")
    assert refused.status_code == 400 and "access-control-allow-origin" not in refused.headers
    allowed = preflight(csrf["Origin"])
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == csrf["Origin"]


def test_csrf_rejection_carries_cors_headers(client, csrf):
    r = client.post(LOGIN, json={}, headers={"Origin": csrf["Origin"]})
    assert r.status_code == 403
    assert r.headers["access-control-allow-origin"] == csrf["Origin"]


def test_rate_limit_blocks_sixth_attempt_and_success_resets(client, csrf, make_user):
    make_user()
    for _ in range(5):
        assert login(client, csrf, password="wrong-password-1").status_code == 401
    blocked = login(client, csrf)  # even the right password is refused while blocked
    assert blocked.status_code == 429 and blocked.json()["code"] == "too_many_requests"
    # a different email is unaffected
    make_user("other@example.com")
    assert login(client, csrf, "other@example.com").status_code == 200


def test_rate_limit_success_resets_counter(client, csrf, make_user):
    make_user()
    for _ in range(4):
        login(client, csrf, password="wrong-password-1")
    assert login(client, csrf).status_code == 200
    for _ in range(4):
        assert login(client, csrf, password="wrong-password-1").status_code == 401
    assert login(client, csrf).status_code == 200


def test_rate_limiter_unit_window_and_ip():
    from app.core.rate_limit import LoginRateLimiter

    now = [0.0]
    limiter = LoginRateLimiter(clock=lambda: now[0])
    for _ in range(5):
        limiter.record_failure("a@x.com", "1.1.1.1")
    assert limiter.is_blocked("a@x.com", "1.1.1.1")
    assert not limiter.is_blocked("a@x.com", "2.2.2.2")
    assert not limiter.is_blocked("b@x.com", "1.1.1.1")
    now[0] = 15 * 60 + 1
    assert not limiter.is_blocked("a@x.com", "1.1.1.1")


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_password_policy(password):
    with pytest.raises(ValueError):
        security.validate_password_policy(password)
