"""AC-078 / AC-020: every protected route is listed here with who may call it. A new route that is
not listed fails `test_every_route_is_classified`."""

import re
import uuid

import pytest

from app.main import app

ID = str(uuid.uuid4())
TASK = {"title": "T", "client_id": ID, "assigned_to": ID, "due_date": "2026-06-15"}

PUBLIC = {  # login/refresh/logout/accept-invitation do their own credential handling
    ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"), ("POST", "/api/v1/auth/accept-invitation"),
}
ADMIN_ONLY = [
    ("GET", "/api/v1/users", None),
    ("POST", "/api/v1/users/invite", {"name": "N", "email": "n@example.com"}),
    ("POST", "/api/v1/users/{id}/resend-invitation", None),
    ("DELETE", "/api/v1/users/{id}/invitation", None),
    ("POST", "/api/v1/users/{id}/deactivate", None),
    ("POST", "/api/v1/users/{id}/reactivate", None),
    ("POST", "/api/v1/tasks", TASK),
    ("PATCH", "/api/v1/tasks/{id}", {"title": "x"}),
    ("DELETE", "/api/v1/tasks/{id}", None),
    ("POST", "/api/v1/tasks/{id}/restore", None),
    ("GET", "/api/v1/tasks/{id}/history", None),
    ("GET", "/api/v1/dashboard/tasks", None),
    ("GET", "/api/v1/clients", None),
    ("POST", "/api/v1/clients", {"name": "Acme"}),
    ("PATCH", "/api/v1/clients/{id}", {"name": "Acme"}),
    ("GET", "/api/v1/billing?month=2026-06-01", None),
    ("POST", "/api/v1/billing", {"client_id": ID, "billing_month": "2026-06-01", "expected_amount": "100.00"}),
    ("PATCH", "/api/v1/billing/{id}", {"notes": "x"}),
]
EMPLOYEE_ONLY = [("GET", "/api/v1/dashboard/my-tasks", None)]
ANY_LOGGED_IN = [  # scoping inside the service is tested elsewhere
    ("GET", "/api/v1/auth/me", None),
    ("GET", "/api/v1/tasks/{id}", None),
    ("POST", "/api/v1/tasks/{id}/status", {"status": "shooting"}),
    ("GET", "/api/v1/submitted-tasks", None),
    ("GET", "/api/v1/chat/messages", None),
    ("GET", "/api/v1/chat/unread-count", None),
    ("POST", "/api/v1/chat/read", None),
    ("POST", "/api/v1/chat/ws-ticket", None),
    ("POST", "/api/v1/chat/messages/{id}/reaction", {"emoji": "👍"}),
]
ALL = ADMIN_ONLY + EMPLOYEE_ONLY + ANY_LOGGED_IN


def url(path):
    return path.replace("{id}", ID)


def test_every_route_is_classified(client):
    spec = client.get("/openapi.json").json()["paths"]
    found = {
        (m.upper(), re.sub(r"\{(user|task|client|billing|message)_id\}", "{id}", p))
        for p, ops in spec.items() if p.startswith("/api/v1") for m in ops
    }
    listed = {(m, p.split("?")[0]) for m, p, _ in ALL} | PUBLIC
    assert found == listed


@pytest.mark.parametrize("method,path,body", ALL)
def test_unauthenticated_is_401(client, csrf, method, path, body):
    assert client.request(method, url(path), json=body, headers=csrf).status_code == 401


@pytest.mark.parametrize("method,path,body", ADMIN_ONLY)
def test_admin_only_routes_reject_employees_and_deactivated_admins(
    client_for, csrf, make_user, db, method, path, body
):
    make_user("emp@example.com")
    gone = make_user("gone@example.com", role="admin")
    emp, ghost = client_for("emp@example.com"), client_for("gone@example.com")
    r = emp.request(method, url(path), json=body, headers=csrf)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    gone.is_active = False
    db.commit()
    assert ghost.request(method, url(path), json=body, headers=csrf).status_code == 401


def test_deactivated_users_are_401_on_every_other_protected_route(
    client_for, csrf, make_user, db
):
    """Employee-only and any-logged-in routes (admin-only ones are covered above)."""
    user = make_user("emp@example.com")
    emp = client_for("emp@example.com")
    user.is_active = False
    db.commit()
    for method, path, body in EMPLOYEE_ONLY + ANY_LOGGED_IN:
        r = emp.request(method, url(path), json=body, headers=csrf)
        assert r.status_code == 401, (method, path)


def test_the_only_websocket_route_is_the_chat_socket():
    """WebSockets are not in OpenAPI; the chat handshake is tested in test_chat.py."""

    def sockets(routes):
        for route in routes:
            router = getattr(route, "original_router", None)
            if router is not None:
                yield from sockets(router.routes)
            elif type(route).__name__ == "APIWebSocketRoute":
                yield route.path

    assert [path.rsplit("/", 1)[-1] for path in sockets(app.routes)] == ["ws"]


@pytest.mark.parametrize("method,path,body", EMPLOYEE_ONLY)
def test_employee_only_routes_reject_admins(client_for, csrf, make_user, method, path, body):
    make_user("a@example.com", role="admin")
    assert client_for("a@example.com").request(method, url(path), json=body, headers=csrf).status_code == 403


def test_employee_own_vs_other_task(client_for, make_user, make_client, make_task):
    admin = make_user("a@example.com", role="admin")
    e1, e2 = make_user("e1@example.com"), make_user("e2@example.com")
    c = make_client()
    mine = make_task(client=c, assignee=e1, creator=admin)
    theirs = make_task(client=c, assignee=e2, creator=admin)
    emp = client_for("e1@example.com")
    assert emp.get(f"/api/v1/tasks/{mine.id}").status_code == 200
    assert emp.get(f"/api/v1/tasks/{theirs.id}").status_code == 404
    assert emp.get("/api/v1/dashboard/my-tasks").status_code == 200


# Routes on one message need a real message: see test_chat_reactions.py.
CHAT_ROUTES = [r for r in ANY_LOGGED_IN if r[1].startswith("/api/v1/chat/") and "{id}" not in r[1]]


@pytest.mark.parametrize("method,path,body", CHAT_ROUTES)
def test_chat_routes_allow_every_active_user(client_for, csrf, make_user, db, method, path, body):
    """The room is shared: not role-gated. Deactivated users are refused (CHAT-007)."""
    make_user("emp@example.com")
    boss = make_user("a@example.com", role="admin")
    emp, admin = client_for("emp@example.com"), client_for("a@example.com")
    for user in (emp, admin):
        assert user.request(method, url(path), json=body, headers=csrf).status_code == 200
    boss.is_active = False
    db.commit()
    assert admin.request(method, url(path), json=body, headers=csrf).status_code == 401
