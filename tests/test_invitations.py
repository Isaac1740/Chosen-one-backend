from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import security
from app.core.config import settings
from app.core.errors import AppError
from app.models.user import User
from app.services import auth_service, invitation_service
from tests.conftest import TEST_PASSWORD

ACCEPT = "/api/v1/auth/accept-invitation"


def test_ac002_only_hash_is_stored(db):
    result = invitation_service.invite(db, "Asha", "Asha@Example.com")
    user = db.scalar(select(User).where(User.id == result.user.id))
    assert user.email == "asha@example.com"
    assert user.role == "employee" and user.is_active and user.password_hash is None
    assert user.invitation_token_hash == security.hash_invitation_token(result.token)
    assert result.token not in (user.invitation_token_hash or "")
    assert len(user.invitation_token_hash) == 64
    assert result.link == f"{settings.FRONTEND_BASE_URL}/accept-invitation/{result.token}"
    assert result.path == f"/accept-invitation/{result.token}"


def test_invite_rejects_duplicate_email_case_insensitive(db, make_user):
    make_user("dup@example.com")
    with pytest.raises(AppError) as exc:
        invitation_service.invite(db, "Dup", "DUP@example.com")
    assert exc.value.status_code == 409


def test_ac070_expiry_is_72h_and_configurable(db, monkeypatch):
    result = invitation_service.invite(db, "A", "a@example.com")
    delta = result.user.invitation_expires_at - datetime.now(UTC)
    assert timedelta(hours=71, minutes=59) < delta <= timedelta(hours=72)
    monkeypatch.setattr(settings, "INVITATION_EXPIRE_HOURS", 1)
    again = invitation_service.resend(db, result.user.id)
    delta = again.user.invitation_expires_at - datetime.now(UTC)
    assert delta <= timedelta(hours=1)


def test_ac070_resend_invalidates_old_token(db):
    first = invitation_service.invite(db, "A", "a@example.com")
    second = invitation_service.resend(db, first.user.id)
    assert second.token != first.token
    with pytest.raises(AppError):
        invitation_service.validate(db, first.token)
    assert invitation_service.validate(db, second.token).id == first.user.id


def test_resend_refuses_non_pending(db, make_user):
    user = make_user()
    with pytest.raises(AppError) as exc:
        invitation_service.resend(db, user.id)
    assert exc.value.status_code == 409


def test_ac003_accept_once_then_generic_error(db):
    result = invitation_service.invite(db, "A", "a@example.com")
    user = auth_service.accept_invitation(db, result.token, TEST_PASSWORD)
    assert user.password_hash.startswith("$argon2id$")
    assert user.invitation_token_hash is None and user.invitation_expires_at is None
    assert user.last_chat_read_at is not None
    with pytest.raises(AppError) as exc:
        auth_service.accept_invitation(db, result.token, TEST_PASSWORD)
    assert exc.value.code == "invalid_invitation"


def test_ac004_expired_and_unknown_share_one_error(db):
    result = invitation_service.invite(db, "A", "a@example.com")
    result.user.invitation_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    errors = []
    for token in (result.token, "no-such-token"):
        with pytest.raises(AppError) as exc:
            auth_service.accept_invitation(db, token, TEST_PASSWORD)
        errors.append((exc.value.status_code, exc.value.code, exc.value.message))
    assert errors[0] == errors[1]


def test_accept_rejects_weak_password(db):
    result = invitation_service.invite(db, "A", "a@example.com")
    with pytest.raises(AppError) as exc:
        auth_service.accept_invitation(db, result.token, "short")
    assert exc.value.status_code == 422
    assert invitation_service.validate(db, result.token)  # token not consumed


def test_pending_cannot_log_in_and_accept_does_not_sign_in(client, csrf, db):
    result = invitation_service.invite(db, "A", "a@example.com")
    body = {"email": "a@example.com", "password": TEST_PASSWORD}
    assert client.post("/api/v1/auth/login", json=body, headers=csrf).status_code == 401
    r = client.post(ACCEPT, json={"token": result.token, "password": TEST_PASSWORD}, headers=csrf)
    assert r.status_code == 200
    assert not r.headers.get_list("set-cookie")  # AC-077
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/login", json=body, headers=csrf).status_code == 200


def test_accept_route_generic_error_and_validation(client, csrf):
    r = client.post(ACCEPT, json={"token": "nope", "password": TEST_PASSWORD}, headers=csrf)
    assert r.status_code == 400 and r.json()["code"] == "invalid_invitation"
    r = client.post(ACCEPT, json={"token": "nope", "password": "short"}, headers=csrf)
    assert r.status_code == 422 and r.json()["details"][0]["field"] == "password"


def test_ac079_revoke_deletes_pending_row_and_refuses_active(db, make_user):
    result = invitation_service.invite(db, "A", "a@example.com")
    invitation_service.revoke(db, result.user.id)
    assert db.scalar(select(User).where(User.email == "a@example.com")) is None
    with pytest.raises(AppError):
        auth_service.accept_invitation(db, result.token, TEST_PASSWORD)
    active = make_user()
    with pytest.raises(AppError) as exc:
        invitation_service.revoke(db, active.id)
    assert exc.value.status_code == 409
    assert db.get(User, active.id) is not None
