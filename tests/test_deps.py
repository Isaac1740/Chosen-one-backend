import uuid

import pytest

from app.api.deps import forbid_or_not_found, permission_denied
from app.core.errors import AppError


def test_helpers(make_user):
    admin = make_user("a@example.com", role="admin")
    emp = make_user("e@example.com")
    other = uuid.uuid4()
    forbid_or_not_found(admin, other)
    forbid_or_not_found(emp, emp.id)
    with pytest.raises(AppError) as exc:
        forbid_or_not_found(emp, other)
    assert exc.value.status_code == 404
    assert permission_denied().status_code == 403


def test_require_admin_route(client, csrf, make_user):
    from fastapi import Depends

    from app.api.deps import require_admin
    from app.main import app

    app.add_api_route("/_probe", lambda user=Depends(require_admin): {"ok": True}, methods=["GET"])
    try:
        make_user("e@example.com")
        make_user("a@example.com", role="admin")
        creds = lambda e: {"email": e, "password": "correct-horse-battery"}  # noqa: E731
        client.post("/api/v1/auth/login", json=creds("e@example.com"), headers=csrf)
        assert client.get("/_probe").status_code == 403
        client.post("/api/v1/auth/login", json=creds("a@example.com"), headers=csrf)
        assert client.get("/_probe").status_code == 200
    finally:
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/_probe"]
