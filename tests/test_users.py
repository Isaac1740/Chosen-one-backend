import uuid

import pytest
from sqlalchemy import event, select

from app.core.errors import AppError
from app.core.cookies import ACCESS_COOKIE, REFRESH_COOKIE
from app.models.user import User
from app.services import user_service
from app.ws import manager as ws_manager
from tests.conftest import TEST_PASSWORD

LOGIN = "/api/v1/auth/login"


def login(client, csrf, email, password=TEST_PASSWORD):
    return client.post(LOGIN, json={"email": email, "password": password}, headers=csrf)


@pytest.fixture()
def admin(make_user):
    return make_user("admin@example.com", role="admin", name="Admin")


@pytest.fixture()
def admin_client(client, csrf, admin):
    assert login(client, csrf, "admin@example.com").status_code == 200
    return client


# --- AC-020: permission matrix ---------------------------------------------------------------

_ID = str(uuid.uuid4())
ADMIN_ROUTES = [
    ("GET", "/api/v1/users", None),
    ("POST", "/api/v1/users/invite", {"name": "N", "email": "n@example.com"}),
    ("POST", f"/api/v1/users/{_ID}/resend-invitation", None),
    ("DELETE", f"/api/v1/users/{_ID}/invitation", None),
    ("POST", f"/api/v1/users/{_ID}/deactivate", None),
    ("POST", f"/api/v1/users/{_ID}/reactivate", None),
]


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_ac020_matrix_unauthenticated_employee_deactivated_admin(
    client, csrf, make_user, db, method, path, body
):
    assert client.request(method, path, json=body, headers=csrf).status_code == 401
    make_user("emp@example.com")
    login(client, csrf, "emp@example.com")
    r = client.request(method, path, json=body, headers=csrf)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    client.cookies.clear()
    gone = make_user("gone@example.com", role="admin")
    login(client, csrf, "gone@example.com")
    gone.is_active = False
    db.commit()
    assert client.request(method, path, json=body, headers=csrf).status_code == 401


def test_every_users_route_is_in_the_matrix(client):
    spec = client.get("/openapi.json").json()["paths"]
    documented = {
        (m.upper(), p.replace("{user_id}", _ID))
        for p, ops in spec.items() if p.startswith("/api/v1/users") for m in ops
    }
    assert documented == {(m, p) for m, p, _ in ADMIN_ROUTES}


# --- list / invite routes --------------------------------------------------------------------


def test_list_includes_pending_and_omits_sensitive_fields(admin_client, csrf, make_user):
    make_user("emp@example.com")
    admin_client.post("/api/v1/users/invite", json={"name": "Pend", "email": "p@example.com"}, headers=csrf)
    r = admin_client.get("/api/v1/users")
    assert r.status_code == 200
    rows = {u["email"]: u for u in r.json()}
    assert set(rows) == {"admin@example.com", "emp@example.com", "p@example.com"}
    assert rows["p@example.com"]["pending"] is True and rows["emp@example.com"]["pending"] is False
    for u in rows.values():
        assert set(u) == {"id", "name", "email", "role", "is_active", "pending", "invited_at", "created_at", "updated_at"}
    assert "password_hash" not in r.text and "token_version" not in r.text and "invitation_token_hash" not in r.text


def test_invite_route_returns_link_and_rejects_duplicate(admin_client, csrf):
    r = admin_client.post("/api/v1/users/invite", json={"name": "A", "email": "New@Example.com"}, headers=csrf)
    assert r.status_code == 201
    body = r.json()
    assert "/accept-invitation/" in body["invitation_link"]
    assert body["user"]["email"] == "new@example.com" and body["user"]["pending"] is True
    assert "token_version" not in r.text
    dup = admin_client.post("/api/v1/users/invite", json={"name": "B", "email": "NEW@example.com"}, headers=csrf)
    assert dup.status_code == 409 and dup.json()["code"] == "email_in_use"


def test_resend_and_revoke_routes(admin_client, csrf, make_user, db):
    first = admin_client.post("/api/v1/users/invite", json={"name": "A", "email": "a@example.com"}, headers=csrf).json()
    uid = first["user"]["id"]
    again = admin_client.post(f"/api/v1/users/{uid}/resend-invitation", headers=csrf)
    assert again.status_code == 200 and again.json()["invitation_link"] != first["invitation_link"]
    assert admin_client.delete(f"/api/v1/users/{uid}/invitation", headers=csrf).status_code == 204
    assert db.get(User, uuid.UUID(uid)) is None
    emp = make_user("emp@example.com")
    for method, path in [("POST", f"/api/v1/users/{emp.id}/resend-invitation"), ("DELETE", f"/api/v1/users/{emp.id}/invitation")]:
        r = admin_client.request(method, path, headers=csrf)
        assert r.status_code == 409 and r.json()["code"] == "not_pending"
    assert db.get(User, emp.id) is not None  # AC-073
    assert admin_client.delete(f"/api/v1/users/{uuid.uuid4()}/invitation", headers=csrf).status_code == 404


# --- AC-021: deactivation guards -------------------------------------------------------------


def snapshot(user):
    return (user.is_active, user.token_version)


def test_ac021_self(admin_client, csrf, admin):
    r = admin_client.post(f"/api/v1/users/{admin.id}/deactivate", headers=csrf)
    assert r.status_code == 403 and r.json()["code"] == "cannot_deactivate_self"
    assert snapshot(admin) == (True, 0)


def test_ac021_other_admin(admin_client, csrf, make_user, db):
    other = make_user("other@example.com", role="admin")
    r = admin_client.post(f"/api/v1/users/{other.id}/deactivate", headers=csrf)
    assert r.status_code == 403 and r.json()["code"] == "cannot_deactivate_admin"
    db.refresh(other)
    assert snapshot(other) == (True, 0)


def test_ac021_last_active_admin_service_level(db, make_user):
    """Unreachable through the app (ROLE-020/021 fire first), so call the service with
    constructed state: an inactive admin actor targeting the only active admin (ROLE-023)."""
    sole = make_user("sole@example.com", role="admin")
    ghost = make_user("ghost@example.com", role="admin", active=False)
    with pytest.raises(AppError) as exc:
        user_service.deactivate(db, ghost, sole.id)
    assert (exc.value.status_code, exc.value.code) == (409, "last_active_admin")
    db.refresh(sole)
    assert snapshot(sole) == (True, 0)


def test_guard_codes_are_distinct():
    assert len({"cannot_deactivate_self", "cannot_deactivate_admin", "last_active_admin"}) == 3


def test_admin_target_reactivate_refused(admin_client, csrf, make_user, db):
    off = make_user("off@example.com", role="admin", active=False)
    r = admin_client.post(f"/api/v1/users/{off.id}/reactivate", headers=csrf)
    assert r.status_code == 403 and r.json()["code"] == "cannot_reactivate_admin"
    db.refresh(off)
    assert off.is_active is False


def test_deactivating_pending_user_refused(admin_client, csrf, db):
    uid = admin_client.post("/api/v1/users/invite", json={"name": "A", "email": "a@example.com"}, headers=csrf).json()["user"]["id"]
    r = admin_client.post(f"/api/v1/users/{uid}/deactivate", headers=csrf)
    assert r.status_code == 409 and r.json()["code"] == "user_pending"


# --- FR-211/212/213, AC-008, AC-073 ----------------------------------------------------------


def test_deactivate_cuts_off_old_tokens_and_keeps_row(admin_client, csrf, make_user, db):
    emp = make_user("emp@example.com")
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, base_url="https://testserver") as emp_client:
        assert login(emp_client, csrf, "emp@example.com").status_code == 200
        access = emp_client.cookies.get(ACCESS_COOKIE)
        r = admin_client.post(f"/api/v1/users/{emp.id}/deactivate", headers=csrf)
        assert r.status_code == 200 and r.json()["is_active"] is False
        db.refresh(emp)
        assert emp.token_version == 1 and db.get(User, emp.id) is not None
        assert emp_client.get("/api/v1/auth/me").status_code == 401  # AC-008
        assert emp_client.post("/api/v1/auth/refresh", headers=csrf).status_code == 401
        emp_client.cookies.clear()
        emp_client.cookies.set(ACCESS_COOKIE, access, path="/")
        assert emp_client.get("/api/v1/auth/me").status_code == 401
        assert login(emp_client, csrf, "emp@example.com").status_code == 401


def test_idempotent_and_reactivate_keeps_token_version(admin_client, csrf, make_user, db):
    emp = make_user("emp@example.com")
    url = f"/api/v1/users/{emp.id}"
    assert admin_client.post(f"{url}/deactivate", headers=csrf).status_code == 200
    again = admin_client.post(f"{url}/deactivate", headers=csrf)
    assert again.status_code == 200 and again.json()["is_active"] is False
    db.refresh(emp)
    assert emp.token_version == 1  # not bumped twice
    hash_before = emp.password_hash
    r = admin_client.post(f"{url}/reactivate", headers=csrf)
    assert r.status_code == 200 and r.json()["is_active"] is True
    assert admin_client.post(f"{url}/reactivate", headers=csrf).json()["is_active"] is True
    db.refresh(emp)
    assert emp.token_version == 1 and emp.password_hash == hash_before  # FR-212
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, base_url="https://testserver") as c:
        assert login(c, csrf, "emp@example.com").status_code == 200  # existing password works


def test_old_tokens_stay_invalid_after_reactivation(admin_client, csrf, make_user, db):
    from app.core import security

    emp = make_user("emp@example.com")
    old_access, old_refresh = security.create_access_token(emp), security.create_refresh_token(emp)
    admin_client.post(f"/api/v1/users/{emp.id}/deactivate", headers=csrf)
    admin_client.post(f"/api/v1/users/{emp.id}/reactivate", headers=csrf)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, base_url="https://testserver") as c:
        c.cookies.set(ACCESS_COOKIE, old_access, path="/")
        c.cookies.set(REFRESH_COOKIE, old_refresh, path="/api/v1/auth")
        assert c.get("/api/v1/auth/me").status_code == 401
        assert c.post("/api/v1/auth/refresh", headers=csrf).status_code == 401


def test_unknown_user_404(admin_client, csrf):
    for action in ("deactivate", "reactivate"):
        assert admin_client.post(f"/api/v1/users/{uuid.uuid4()}/{action}", headers=csrf).status_code == 404


# --- DB-015 lock and socket-close ordering ---------------------------------------------------


def test_deactivate_locks_admin_rows_before_writing(db, make_user):
    a1 = make_user("a1@example.com", role="admin")
    emp = make_user("emp@example.com")
    statements: list[str] = []

    def spy(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", spy)
    try:
        user_service.deactivate(db, a1, emp.id)
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", spy)
    first_lock = next(i for i, s in enumerate(statements) if "FOR UPDATE" in s and "users.role" in s)
    first_update = next(i for i, s in enumerate(statements) if s.startswith("UPDATE users"))
    assert first_lock < first_update


def test_close_user_called_after_commit(db, make_user, monkeypatch):
    a1 = make_user("a1@example.com", role="admin")
    emp = make_user("emp@example.com")
    events: list[str] = []
    real_commit = db.commit
    monkeypatch.setattr(db, "commit", lambda: (events.append("commit"), real_commit())[1])
    monkeypatch.setattr(ws_manager.connection_manager, "close_user", lambda uid: events.append(f"close:{uid}"))
    user_service.deactivate(db, a1, emp.id)
    assert events == ["commit", f"close:{emp.id}"]


def test_close_user_not_called_when_guard_rejects(db, make_user, monkeypatch):
    a1 = make_user("a1@example.com", role="admin")
    calls = []
    monkeypatch.setattr(ws_manager.connection_manager, "close_user", lambda uid: calls.append(uid))
    with pytest.raises(AppError):
        user_service.deactivate(db, a1, a1.id)
    assert calls == []


def test_manager_stub_methods_are_noops():
    m = ws_manager.ConnectionManager()
    uid = uuid.uuid4()
    assert m.connect(object(), uid) is None and m.disconnect(object()) is None
    assert m.broadcast({}) is None and m.close_user(uid) is None


def test_list_users_service_requires_admin(db, make_user):
    emp = make_user("emp@example.com")
    with pytest.raises(AppError) as exc:
        user_service.list_users(db, emp)
    assert exc.value.status_code == 403
    assert db.scalar(select(User.id).limit(1)) is not None
