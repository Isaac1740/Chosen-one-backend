"""Client routes, admin only (FR-270..271, ROLE-010). No DELETE: clients are deactivated (OQ-37)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models.user import User
from app.schemas.billing import ClientCreate, ClientOut, ClientUpdate
from app.services import client_service

router = APIRouter(prefix="/clients", tags=["clients"])


@router.get("", response_model=list[ClientOut])
def list_clients(active_only: bool = False, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return client_service.list_clients(db, actor, active_only)


@router.post("", response_model=ClientOut, status_code=201)
def create_client(body: ClientCreate, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    return client_service.create(db, actor, body.name, body.contact_details)


@router.patch("/{client_id}", response_model=ClientOut)
def update_client(
    client_id: uuid.UUID, body: ClientUpdate, actor: User = Depends(require_admin), db: Session = Depends(get_db)
):
    return client_service.update(db, actor, client_id, body.model_dump(exclude_unset=True))
