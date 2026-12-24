"""Clients (FR-270, FR-271, FR-283, OQ-37, OQ-52). Clients are deactivated, never deleted."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import not_found, permission_denied
from app.core.errors import AppError
from app.models.client import Client
from app.models.enums import UserRole
from app.models.user import User


def _require_admin(actor: User) -> None:
    if actor.role != UserRole.ADMIN.value:
        raise permission_denied()


def _name_in_use() -> AppError:
    return AppError(409, "client_name_in_use", "A client with this name already exists.")


def _name_taken(db: Session, name: str, exclude: uuid.UUID | None = None) -> bool:
    stmt = select(Client.id).where(func.lower(Client.name) == name.lower())
    if exclude is not None:
        stmt = stmt.where(Client.id != exclude)
    return db.scalar(stmt) is not None


def list_clients(db: Session, actor: User, active_only: bool = False) -> list[Client]:
    """Inactive clients are included unless `active_only` is set. Ordered by name."""
    _require_admin(actor)
    stmt = select(Client).order_by(func.lower(Client.name), Client.id)
    if active_only:
        stmt = stmt.where(Client.is_active.is_(True))
    return list(db.scalars(stmt))


def create(db: Session, actor: User, name: str, contact_details: str | None = None) -> Client:
    _require_admin(actor)
    name = name.strip()
    if _name_taken(db, name):
        raise _name_in_use()
    client = Client(name=name, contact_details=contact_details, is_active=True)
    db.add(client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_in_use() from None
    return client


def update(db: Session, actor: User, client_id: uuid.UUID, fields: dict) -> Client:
    """`fields` holds only the keys the caller sent. Never touches tasks or billing (OQ-37)."""
    _require_admin(actor)
    client = db.get(Client, client_id, with_for_update=True)
    if client is None:
        raise not_found("Client")
    if fields.get("name") is not None:
        name = fields["name"].strip()
        if name != client.name:
            if _name_taken(db, name, exclude=client.id):
                raise _name_in_use()
            client.name = name
    if "contact_details" in fields:
        client.contact_details = fields["contact_details"]
    if fields.get("is_active") is not None:
        client.is_active = fields["is_active"]  # same value is a harmless no-op
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_in_use() from None
    return client
