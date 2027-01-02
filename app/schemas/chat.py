import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ReactionOut(BaseModel):
    user_id: uuid.UUID
    user_name: str
    emoji: str


class ReactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    emoji: str | None  # null removes the caller's reaction


class WsTicketOut(BaseModel):
    ticket: str
    expires_in: int  # seconds


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    sender_id: uuid.UUID
    sender_name: str
    message: str
    created_at: datetime
    reactions: list[ReactionOut] = []


class ChatHistoryPage(BaseModel):
    items: list[ChatMessageOut]
    next_cursor: str | None
