import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class AdminUserOut(BaseModel):
    """Safe fields only: never password_hash, token_version or invitation_* (SEC-021)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    role: str
    is_active: bool
    pending: bool
    invited_at: datetime | None
    created_at: datetime
    updated_at: datetime


class InviteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr


class InvitationOut(BaseModel):
    user: AdminUserOut
    invitation_link: str
    invitation_path: str
