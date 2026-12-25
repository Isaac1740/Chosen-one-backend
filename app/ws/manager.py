"""In-memory ConnectionManager for the single chat room (CHAT-006: one process, no Redis).

`connect`, `disconnect`, `broadcast`, `send`, `close` and `close_user` are synchronous and safe
to call from any thread, so sync routes (user deactivation) can use them. Each connection
remembers the event loop it belongs to; work is handed to that loop with
`call_soon_threadsafe`. A connection registered outside a running loop can receive nothing,
so sending to it or closing it is a no-op.

Each connection has one outbox that only `run_sender` drains, so a socket never has two
concurrent writers and a slow client does not delay the others.
"""

import asyncio
import logging
import threading
import uuid
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

OUTBOX_LIMIT = 100  # frames waiting for one slow client before it is dropped

CLOSE_TOKEN_EXPIRED = 4401  # refresh, then reconnect
CLOSE_ACCESS_REVOKED = 4403  # user deactivated
CLOSE_TRY_AGAIN_LATER = 1013  # outbox overflow


class _Close:
    def __init__(self, code: int, reason: str) -> None:
        self.code = code
        self.reason = reason


class _Connection:
    def __init__(self, websocket: Any, user_id: uuid.UUID) -> None:
        self.websocket = websocket
        self.user_id = user_id
        try:
            self.loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None
        self.outbox: asyncio.Queue = asyncio.Queue()
        self.closing = False


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[uuid.UUID, list[_Connection]] = {}
        self._lock = threading.Lock()

    # --- registry ---------------------------------------------------------------------------

    def connect(self, websocket: Any, user_id: uuid.UUID) -> None:
        """Register a socket. Frames queue up until `run_sender` runs (after accept)."""
        with self._lock:
            self._connections.setdefault(user_id, []).append(_Connection(websocket, user_id))

    def disconnect(self, websocket: Any) -> None:
        with self._lock:
            for user_id, connections in list(self._connections.items()):
                connections[:] = [c for c in connections if c.websocket is not websocket]
                if not connections:
                    del self._connections[user_id]

    def _find(self, websocket: Any) -> _Connection | None:
        with self._lock:
            for connections in self._connections.values():
                for connection in connections:
                    if connection.websocket is websocket:
                        return connection
        return None

    def _open(self) -> list[_Connection]:
        with self._lock:
            return [c for group in self._connections.values() for c in group if not c.closing]

    # --- sending and closing ----------------------------------------------------------------

    def broadcast(self, message: dict[str, Any]) -> None:
        for connection in self._open():
            self._on_loop(connection, self._enqueue, connection, message)

    def send(self, websocket: Any, message: dict[str, Any]) -> None:
        """One frame to one socket (error frames)."""
        connection = self._find(websocket)
        if connection is not None and not connection.closing:
            self._on_loop(connection, self._enqueue, connection, message)

    def close(self, websocket: Any, code: int, reason: str) -> None:
        connection = self._find(websocket)
        if connection is not None:
            self._close(connection, code, reason)

    def close_user(self, user_id: uuid.UUID) -> None:
        """Close every open socket of this user (SEC-063, CHAT-007)."""
        with self._lock:
            connections = list(self._connections.get(user_id, []))
        for connection in connections:
            self._close(connection, CLOSE_ACCESS_REVOKED, "access_revoked")

    def _close(self, connection: _Connection, code: int, reason: str) -> None:
        with self._lock:
            if connection.closing:
                return
            connection.closing = True  # from this moment no broadcast picks it up
        self._on_loop(connection, self._enqueue_close, connection, _Close(code, reason))

    def _on_loop(self, connection: _Connection, callback: Callable, *args: Any) -> None:
        if connection.loop is None:
            return
        try:
            connection.loop.call_soon_threadsafe(callback, *args)
        except RuntimeError:  # the loop has shut down
            self.disconnect(connection.websocket)

    def _enqueue(self, connection: _Connection, message: dict[str, Any]) -> None:
        if connection.outbox.qsize() >= OUTBOX_LIMIT:
            self._close(connection, CLOSE_TRY_AGAIN_LATER, "too_slow")
        else:
            connection.outbox.put_nowait(message)

    def _enqueue_close(self, connection: _Connection, close: _Close) -> None:
        while not connection.outbox.empty():  # nothing more is delivered to a revoked socket
            connection.outbox.get_nowait()
        connection.outbox.put_nowait(close)

    async def run_sender(self, websocket: Any) -> None:
        """Write queued frames to an accepted socket. Returns after closing it, or when a send
        fails (the socket is then dropped)."""
        connection = self._find(websocket)
        if connection is None:
            return
        try:
            while True:
                item = await connection.outbox.get()
                if isinstance(item, _Close):
                    await websocket.close(code=item.code, reason=item.reason)
                    return
                await websocket.send_json(item)
        except Exception:
            logger.debug("Chat socket send failed; dropping the connection", exc_info=True)
            self.disconnect(websocket)


connection_manager = ConnectionManager()
