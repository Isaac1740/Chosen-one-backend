"""Chat WebSocket (CHAT-002/003/011, SEC-060..064). See `/api/v1/chat/ws`.

Client to server:  {"type": "auth", "ticket": "..."}        (first frame, once)
                   {"type": "message", "text": "..."}
Server to client:  {"type": "ready"}                          (the ticket was accepted)
                   {"type": "message", "id", "sender_id", "sender_name", "text", "created_at"}
                   {"type": "reaction", "message_id", "reactions": [{"user_id", "user_name", "emoji"}]}
                   {"type": "error", "code", "message"}          (to the sender only)

The handshake is checked for its Origin; the socket is then authenticated by a single-use ticket
from `POST /api/v1/chat/ws-ticket` (see `app/ws/tickets.py`). Cookies and the query string are
never read. Until the ticket is accepted the socket receives nothing, must send it within a few
seconds, and counts against a limit.

Close codes: 1008 refused, 4401 session expired or no longer valid (refresh and reconnect),
4403 user deactivated, 1013 client too slow or too many sockets waiting to authenticate.
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError
from app.core.rate_limit import MessageRateLimiter
from app.db.session import SessionFactory, get_session_factory
from app.schemas.chat import ChatMessageOut
from app.services import auth_service, chat_service
from app.ws.manager import CLOSE_TOKEN_EXPIRED, CLOSE_TRY_AGAIN_LATER, connection_manager
from app.ws.tickets import SocketSession, ticket_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

# 2000 characters can take up to 24,000 bytes of JSON (\uXXXX\uXXXX escapes), so this cap never
# rejects a legal message; the character limit itself is enforced by the service.
MAX_FRAME_BYTES = 32 * 1024
POLICY_VIOLATION = 1008
AUTH_TIMEOUT_SECONDS = 5.0
MAX_AUTH_FRAME_CHARS = 256
MAX_PENDING_SOCKETS = 100  # accepted but not yet authenticated

_pending = 0  # only touched on the event loop


def _authorised(sessions: SessionFactory, session: SocketSession) -> bool:
    with sessions() as db:
        try:
            auth_service.current_user(db, session.user_id, session.version)
        except AppError:
            return False
    return True


def _error(websocket: WebSocket, code: str, message: str) -> None:
    connection_manager.send(websocket, {"type": "error", "code": code, "message": message})


def _persist_and_broadcast(
    websocket: WebSocket, sessions: SessionFactory, session: SocketSession, text: str
) -> None:
    """Runs in a worker thread, as one unit: a saved message is always broadcast, even if the
    socket is being closed meanwhile. Nothing is broadcast unless the save succeeded (OQ-59)."""
    try:
        with sessions() as db:
            # Re-checked per message: deactivation, logout and expiry also stop sending.
            if session.expires_at.timestamp() <= time.time():
                raise auth_service.unauthorized()
            user = auth_service.current_user(db, session.user_id, session.version)
            message = chat_service.post_message(db, user, text)
            saved = ChatMessageOut(
                id=message.id, sender_id=message.sender_id, sender_name=user.name,
                message=message.message, created_at=message.created_at,
            ).model_dump(mode="json")
    except AppError as exc:
        if exc.status_code == 401:
            connection_manager.close(websocket, CLOSE_TOKEN_EXPIRED, "unauthorized")
        else:
            _error(websocket, exc.code, exc.details[0]["message"] if exc.details else exc.message)
        return
    except Exception:
        logger.exception("Could not save a chat message")
        _error(websocket, "internal_error", "Your message was not sent. Please try again.")
        return
    saved["text"] = saved.pop("message")
    connection_manager.broadcast({"type": "message", **saved})


async def _receive(
    websocket: WebSocket, sessions: SessionFactory, session: SocketSession
) -> None:
    limiter = MessageRateLimiter()
    while True:
        event = await websocket.receive()
        if event["type"] == "websocket.disconnect":
            return
        if not limiter.allow():  # counts every frame, valid or not (SEC-064)
            _error(websocket, "too_many_requests", "You are sending messages too quickly.")
            continue
        raw = event.get("text")
        if raw is None:
            _error(websocket, "invalid_frame", "Only JSON text frames are accepted.")
            continue
        if len(raw.encode("utf-8", "surrogatepass")) > MAX_FRAME_BYTES:
            _error(websocket, "validation_error", "Message is too large.")
            continue
        try:
            frame = json.loads(raw)
        except (ValueError, RecursionError):
            frame = None
        if (
            not isinstance(frame, dict)
            or frame.get("type") != "message"
            or not isinstance(frame.get("text"), str)
        ):
            _error(websocket, "invalid_frame", 'Expected {"type": "message", "text": "..."}.')
            continue
        # Only `text` is read: the sender is whoever authenticated the connection (CHAT-011).
        await run_in_threadpool(_persist_and_broadcast, websocket, sessions, session, frame["text"])


async def _serve(
    websocket: WebSocket, sessions: SessionFactory, session: SocketSession
) -> None:
    # OQ-49, SEC-063: close exactly when the access token behind the ticket expires.
    expiry = asyncio.get_running_loop().call_later(
        max(0.0, session.expires_at.timestamp() - time.time()),
        connection_manager.close, websocket, CLOSE_TOKEN_EXPIRED, "token_expired",
    )
    tasks = [
        asyncio.create_task(connection_manager.run_sender(websocket)),
        asyncio.create_task(_receive(websocket, sessions, session)),
    ]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()  # surface unexpected errors
    finally:
        expiry.cancel()
        for task in tasks:
            task.cancel()
        # Not `gather`: it can replace the server's cancellation with an unrecognised one.
        await asyncio.wait(tasks)


async def _authenticate(websocket: WebSocket) -> SocketSession | None:
    """Read the first frame and redeem its ticket. Closes the socket and returns None if it
    is missing, late or not good."""
    try:
        event = await asyncio.wait_for(websocket.receive(), AUTH_TIMEOUT_SECONDS)
    except TimeoutError:
        await websocket.close(code=POLICY_VIOLATION)
        return None
    if event["type"] == "websocket.disconnect":
        return None
    raw, frame = event.get("text"), None
    if raw is not None and len(raw) <= MAX_AUTH_FRAME_CHARS:
        try:
            frame = json.loads(raw)
        except (ValueError, RecursionError):
            pass
    session = None
    if (
        isinstance(frame, dict)
        and frame.get("type") == "auth"
        and isinstance(frame.get("ticket"), str)
    ):
        session = ticket_store.redeem(frame["ticket"])
    if session is None:
        await websocket.close(code=POLICY_VIOLATION)
    elif session.expires_at.timestamp() <= time.time():
        await websocket.close(code=CLOSE_TOKEN_EXPIRED)
        return None
    return session


@router.websocket("/ws")
async def chat_socket(
    websocket: WebSocket, sessions: SessionFactory = Depends(get_session_factory)
) -> None:
    global _pending
    if websocket.headers.get("origin") not in settings.cors_origins:
        await websocket.close(code=POLICY_VIOLATION)
        return
    if _pending >= MAX_PENDING_SOCKETS:
        await websocket.close(code=CLOSE_TRY_AGAIN_LATER)
        return

    _pending += 1
    try:
        await websocket.accept()
        session = await _authenticate(websocket)
    finally:
        _pending -= 1
    if session is None:
        return

    # Register before the database check: a deactivation that commits before the check fails
    # it, and one that commits after finds this connection and closes it.
    connection_manager.connect(websocket, session.user_id)
    try:
        if not await run_in_threadpool(_authorised, sessions, session):
            await websocket.close(code=POLICY_VIOLATION)
            return
        # Sent directly, ahead of anything queued: `_serve` has not started the sender yet.
        await websocket.send_json({"type": "ready"})
        await _serve(websocket, sessions, session)
    except WebSocketDisconnect:
        pass
    finally:
        connection_manager.disconnect(websocket)
