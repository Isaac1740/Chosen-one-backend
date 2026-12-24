"""Auth routes (FR-100..105, FR-200..207). There is deliberately no signup route (AC-001)."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_for_logout
from app.core.cookies import REFRESH_COOKIE, clear_auth_cookies, set_auth_cookies
from app.core.errors import AppError, error_response
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import AcceptInvitationRequest, LoginRequest, UserOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    pair = auth_service.login(db, body.email, body.password, client_ip=ip)
    set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair.user


@router.post("/refresh", response_model=UserOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    try:
        if not token:
            raise auth_service.unauthorized()
        pair = auth_service.refresh(db, token)
    except AppError as exc:
        failure = error_response(exc.status_code, exc.code, exc.message, exc.details)
        clear_auth_cookies(failure)
        return failure
    set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair.user


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    user: User = Depends(get_user_for_logout),
    db: Session = Depends(get_db),
):
    auth_service.logout(db, user)
    clear_auth_cookies(response)
    return None


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/accept-invitation", status_code=200)
def accept_invitation(body: AcceptInvitationRequest, db: Session = Depends(get_db)):
    """Sets the password. Does not sign the user in (OQ-22, AC-077)."""
    auth_service.accept_invitation(db, body.token, body.password)
    return {"status": "password_set"}
