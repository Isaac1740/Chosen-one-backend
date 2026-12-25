import uuid
from datetime import datetime

from pydantic import BaseModel


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    sender_id: uuid.UUID
    sender_name: str
    message: str
    created_at: datetime


class ChatHistoryPage(BaseModel):
    items: list[ChatMessageOut]
    next_cursor: str | None
