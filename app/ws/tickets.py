"""Single-use tickets that authenticate the chat socket (SEC-061).

The browser reaches REST through the frontend's proxy, so its auth cookies belong to the
frontend's host and are not sent to the socket on this one. An authenticated, CSRF-checked REST
call issues a ticket instead, and the socket presents it in its first frame.

Held in memory, like the chat connections (CHAT-006: one process). Only a hash of each ticket
is kept. A restart forgets them all, and clients just ask for another.
"""

import hashlib
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

TICKET_TTL_SECONDS = 30
MAX_PER_USER = 10  # one per tab connecting at once; the oldest is dropped


@dataclass(frozen=True)
class SocketSession:
    """What the access token behind a ticket said. The socket may live no longer than it."""

    user_id: uuid.UUID
    version: int
    expires_at: datetime


class TicketStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # Insertion order is issue order, which is also expiry order.
        self._tickets: dict[str, tuple[float, SocketSession]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _hash(ticket: str) -> str:
        return hashlib.sha256(ticket.encode("utf-8", "surrogatepass")).hexdigest()

    def _prune(self) -> None:
        now = self._clock()
        for key, (deadline, _) in list(self._tickets.items()):
            if deadline > now:
                break
            del self._tickets[key]

    def issue(self, session: SocketSession) -> str:
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            self._prune()
            own = [k for k, (_, s) in self._tickets.items() if s.user_id == session.user_id]
            for key in own[: max(0, len(own) - MAX_PER_USER + 1)]:
                del self._tickets[key]
            self._tickets[self._hash(ticket)] = (self._clock() + TICKET_TTL_SECONDS, session)
        return ticket

    def redeem(self, ticket: str) -> SocketSession | None:
        """The session, once. None if unknown, already used or expired."""
        with self._lock:
            self._prune()
            entry = self._tickets.pop(self._hash(ticket), None)
            if entry is None or entry[0] <= self._clock():
                return None
        return entry[1]


ticket_store = TicketStore()
