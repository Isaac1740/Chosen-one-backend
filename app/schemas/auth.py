import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import validate_password_policy


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    password: str

    @field_validator("password")
    @classmethod
    def _policy(cls, value: str) -> str:
        return validate_password_policy(value)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    role: str


class InviteInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
