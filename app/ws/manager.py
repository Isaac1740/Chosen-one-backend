"""ConnectionManager STUB (plan Phase 5 replaces it with the real in-memory manager, CHAT-006).

All methods are no-ops so callers (user deactivation) can be written now. Keep the method
names; the real implementation is a drop-in apart from possibly becoming async.
"""

import uuid
from typing import Any


class ConnectionManager:
    def connect(self, websocket: Any, user_id: uuid.UUID) -> None:
        return None

    def disconnect(self, websocket: Any) -> None:
        return None

    def broadcast(self, message: dict[str, Any]) -> None:
        return None

    def close_user(self, user_id: uuid.UUID) -> None:
        """Close every open socket of this user (SEC-063, CHAT-007)."""
        return None


connection_manager = ConnectionManager()
