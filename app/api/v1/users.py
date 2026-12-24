"""Admin-only user management (FR-110..113, FR-210..213, ROLE-020..025)."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models.user import User
from app.schemas.users import AdminUserOut, InvitationOut, InviteRequest
from app.services import invitation_service, user_service

router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(require_admin)])


def _safe(user: User) -> AdminUserOut:
    return AdminUserOut(**user_service.to_safe(user))


def _invitation(result: invitation_service.InvitationResult) -> InvitationOut:
    return InvitationOut(
        user=_safe(result.user), invitation_link=result.link, invitation_path=result.path
    )


@router.get("", response_model=list[AdminUserOut])
def list_users(actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [_safe(u) for u in user_service.list_users(db, actor)]


@router.post("/invite", response_model=InvitationOut, status_code=201)
def invite(body: InviteRequest, db: Session = Depends(get_db)):
    return _invitation(invitation_service.invite(db, body.name, body.email))


@router.post("/{user_id}/resend-invitation", response_model=InvitationOut)
def resend_invitation(user_id: uuid.UUID, db: Session = Depends(get_db)):
    return _invitation(invitation_service.resend(db, user_id))


@router.delete("/{user_id}/invitation", status_code=204)
def revoke_invitation(user_id: uuid.UUID, db: Session = Depends(get_db)):
    invitation_service.revoke(db, user_id)
    return Response(status_code=204)


@router.post("/{user_id}/deactivate", response_model=AdminUserOut)
def deactivate(user_id: uuid.UUID, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _safe(user_service.deactivate(db, actor, user_id))


@router.post("/{user_id}/reactivate", response_model=AdminUserOut)
def reactivate(user_id: uuid.UUID, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _safe(user_service.reactivate(db, actor, user_id))
