"""Chat: AC-050..053, SEC-061..064, OQ-49/54/55/59/60/62, CHAT-011.

WebSockets use Starlette's TestClient (`websocket_connect`). Both ends of a conversation go
through the one `client`, so they share an event loop as they would in the single server
process. `receive_json` blocks, so "nothing was broadcast" is shown by sending a later marker
message and checking that it is the next frame to arrive.
"""

import json
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

from app.api.v1 import chat_ws
from app.core import security
from app.core.config import settings
from app.core.rate_limit import CHAT_MAX_MESSAGES, MessageRateLimiter
from app.models.chat_message import ChatMessage
from app.services import chat_service, invitation_service
from app.ws.tickets import (
    MAX_PER_USER,
    TICKET_TTL_SECONDS,
    SocketSession,
    TicketStore,
    ticket_store,
)

WS = "/api/v1/chat/ws"


def headers(*, origin=None):
    return {"origin": origin or settings.cors_origins[0]}


def ticket(user, *, expires_in=600):
    expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
    return ticket_store.issue(SocketSession(user.id, user.token_version, expires_at))


@contextmanager
def connect(client, user, *, expires_in=600, origin=None):
    """An authenticated chat socket, past its `ready` frame."""
    with client.websocket_connect(WS, headers=headers(origin=origin)) as ws:
        ws.send_json({"type": "auth", "ticket": ticket(user, expires_in=expires_in)})
        assert ws.receive_json() == {"type": "ready"}
        yield ws


def auth_refused(client, frame):
    """The close code after an unacceptable first frame."""
    with client.websocket_connect(WS, headers=headers()) as ws:
        ws.send_text(frame if isinstance(frame, str) else json.dumps(frame))
        return closed_with(ws)


def say(ws, text):
    ws.send_json({"type": "message", "text": text})


def refused(client, request_headers, url=WS):
    """The handshake itself fails: `websocket_connect` never yields a socket."""
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(url, headers=request_headers):
            pytest.fail("the handshake was accepted")
    return exc.value.code


def closed_with(ws):
    with pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    return exc.value.code


def saved(db):
    return db.scalar(select(func.count()).select_from(ChatMessage))


@pytest.fixture()
def add_message(db):
    def _add(sender, text, *, at=None, message_id=None):
        row = ChatMessage(
            id=message_id or uuid.uuid4(), sender_id=sender.id, message=text,
            created_at=at or datetime.now(UTC),
        )
        db.add(row)
        db.commit()
        return row

    return _add


@pytest.fixture()
def pair(make_user):
    return make_user("a@example.com", name="Asha"), make_user("b@example.com", name="Bilal")


# --- live messages and history -------------------------------------------------------------


def test_message_reaches_every_connected_socket(client, db, pair):
    """AC-050, CHAT-004."""
    asha, bilal = pair
    with connect(client, asha) as a, \
            connect(client, bilal) as b, \
            connect(client, bilal) as second_tab:
        say(a, "  hello  ")
        frames = [ws.receive_json() for ws in (a, b, second_tab)]
        say(a, "marker")
        assert a.receive_json()["text"] == "marker"  # the sender got "hello" exactly once
    row = db.scalar(select(ChatMessage).where(ChatMessage.message == "hello"))
    assert frames[0] == frames[1] == frames[2]
    frame = frames[1]
    assert set(frame) == {"type", "id", "sender_id", "sender_name", "text", "created_at", "reactions"}
    assert frame["type"] == "message" and frame["text"] == "hello"
    assert frame["id"] == str(row.id)
    assert frame["sender_id"] == str(asha.id) and frame["sender_name"] == "Asha"
    assert datetime.fromisoformat(frame["created_at"]) == row.created_at


def test_history_survives_reconnect(client, client_for, pair, add_message):
    """AC-051, CHAT-001: newest first, and both users see the whole room."""
    asha, bilal = pair
    add_message(bilal, "older", at=datetime.now(UTC) - timedelta(days=1))
    with connect(client, asha) as a:
        say(a, "from asha")
        a.receive_json()
    with connect(client, asha):
        pass
    for email in ("a@example.com", "b@example.com"):
        page = client_for(email).get("/api/v1/chat/messages").json()
        assert [m["message"] for m in page["items"]] == ["from asha", "older"]
        assert [m["sender_name"] for m in page["items"]] == ["Asha", "Bilal"]
        assert page["next_cursor"] is None
        assert set(page["items"][0]) == {"id", "sender_id", "sender_name", "message", "created_at", "reactions"}


def test_ties_are_ordered_by_id_and_pages_do_not_skip_or_repeat(client_for, pair, add_message):
    """OQ-55, API-031, CHAT-013."""
    asha, _ = pair
    same = datetime(2026, 6, 1, 12, tzinfo=UTC)
    ids = sorted((uuid.uuid4() for _ in range(5)), reverse=True)
    for index in (2, 0, 4, 1, 3):
        add_message(asha, f"m{index}", at=same, message_id=ids[index])
    http = client_for("a@example.com")

    seen, cursor = [], None
    for _ in range(3):
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = http.get("/api/v1/chat/messages", params=params).json()
        seen += [m["id"] for m in page["items"]]
        cursor = page["next_cursor"]
        add_message(asha, "newer", at=same + timedelta(hours=1))  # must not shift older pages
    assert seen == [str(i) for i in ids] and cursor is None


def test_history_page_limits_and_bad_cursor(client_for, pair, add_message):
    asha, _ = pair
    for index in range(chat_service.MAX_PAGE_SIZE + 1):
        add_message(asha, f"m{index}")
    http = client_for("a@example.com")
    assert len(http.get("/api/v1/chat/messages").json()["items"]) == chat_service.DEFAULT_PAGE_SIZE
    full = http.get("/api/v1/chat/messages", params={"limit": chat_service.MAX_PAGE_SIZE}).json()
    assert len(full["items"]) == chat_service.MAX_PAGE_SIZE and full["next_cursor"]
    for params in ({"limit": 0}, {"limit": chat_service.MAX_PAGE_SIZE + 1}, {"cursor": "nonsense"}):
        response = http.get("/api/v1/chat/messages", params=params)
        assert response.status_code == 422 and response.json()["code"] == "validation_error"


def test_deactivated_senders_messages_stay_visible(client_for, db, pair, add_message):
    """OQ-62."""
    asha, bilal = pair
    add_message(bilal, "before leaving")
    bilal.is_active = False
    db.commit()
    items = client_for("a@example.com").get("/api/v1/chat/messages").json()["items"]
    assert [(m["sender_name"], m["message"]) for m in items] == [("Bilal", "before leaving")]


# --- validation, sender identity, persistence ----------------------------------------------


def test_blank_and_too_long_messages_are_refused(client, db, pair):
    """OQ-54, CHAT-011: the limit is in characters, after trimming."""
    with connect(client, pair[0]) as ws:
        for text in ("", "   \n\t ", "x" * 2001, "nul\x00", "half \ud800"):
            ws.send_text('{"type": "message", "text": %s}' % _json(text))
            frame = ws.receive_json()
            assert (frame["type"], frame["code"]) == ("error", "validation_error"), repr(text)
        assert saved(db) == 0
        say(ws, "  " + "é" * 2000 + "  ")
        assert ws.receive_json()["text"] == "é" * 2000


def _json(text):
    return json.dumps(text)  # ASCII escapes, so surrogates can travel in the frame


def test_bad_frames_get_an_error_and_the_socket_stays_open(client, db, pair):
    bad = ["not json", "[1]", '{"type": "typing"}', '{"type": "message"}',
           '{"type": "message", "text": 5}']
    with connect(client, pair[0]) as ws:
        for raw in bad:
            ws.send_text(raw)
            assert ws.receive_json()["code"] == "invalid_frame", raw
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["code"] == "invalid_frame"
        ws.send_text("x" * (32 * 1024 + 1))
        assert ws.receive_json()["code"] == "validation_error"
        say(ws, "still here")
        assert ws.receive_json()["text"] == "still here"
    assert saved(db) == 1


def test_sender_comes_from_the_connection_not_the_payload(client, db, pair):
    """CHAT-011."""
    asha, bilal = pair
    with connect(client, asha) as ws:
        ws.send_json({"type": "message", "text": "spoof", "sender_id": str(bilal.id),
                      "sender_name": "Bilal"})
        frame = ws.receive_json()
    assert (frame["sender_id"], frame["sender_name"]) == (str(asha.id), "Asha")
    assert db.scalar(select(ChatMessage.sender_id)) == asha.id


def test_failed_save_tells_only_the_sender(client, db, pair, monkeypatch):
    """OQ-59, CHAT-003."""
    asha, bilal = pair

    def broken(*args, **kwargs):
        raise RuntimeError("database is down: secret detail")

    with connect(client, asha) as a, \
            connect(client, bilal) as b:
        with monkeypatch.context() as patch:
            patch.setattr(chat_service, "post_message", broken)
            say(a, "lost")
            error = a.receive_json()
        assert (error["type"], error["code"]) == ("error", "internal_error")
        assert "secret" not in error["message"]
        say(a, "marker")
        assert b.receive_json()["text"] == "marker"  # nothing about "lost" reached the other user
        assert a.receive_json()["text"] == "marker"
    assert saved(db) == 1


def test_message_is_saved_before_it_is_broadcast(client, db, pair, monkeypatch):
    """OQ-59: at broadcast time the row already exists."""
    from app.ws.manager import connection_manager

    counts = []
    real = connection_manager.broadcast
    monkeypatch.setattr(
        connection_manager, "broadcast", lambda frame: (counts.append(saved(db)), real(frame))
    )
    with connect(client, pair[0]) as ws:
        say(ws, "one")
        ws.receive_json()
    assert counts == [1]


# --- rate limit -----------------------------------------------------------------------------


def test_rate_limit_is_per_connection(client, db, pair):
    """SEC-064."""
    asha, _ = pair
    with connect(client, asha) as ws:
        for index in range(CHAT_MAX_MESSAGES):
            say(ws, f"m{index}")
            assert ws.receive_json()["type"] == "message"
        say(ws, "one too many")
        frame = ws.receive_json()
        assert (frame["type"], frame["code"]) == ("error", "too_many_requests")
        assert saved(db) == CHAT_MAX_MESSAGES
        with connect(client, asha) as other_tab:
            say(other_tab, "own window")
            assert other_tab.receive_json()["text"] == "own window"


def test_rate_limit_window_slides():
    now = [0.0]
    limiter = MessageRateLimiter(max_messages=2, window_seconds=10, clock=lambda: now[0])
    assert limiter.allow() and limiter.allow() and not limiter.allow()
    now[0] = 9.9
    assert not limiter.allow()
    now[0] = 10.0
    assert limiter.allow()


# --- handshake ------------------------------------------------------------------------------


def test_only_a_valid_ticket_authenticates(client, db, make_user):
    """AC-052, SEC-061."""
    ok = make_user("ok@example.com")
    gone = make_user("gone@example.com", active=False)
    pending = make_user("pending@example.com", password=None)
    stale = ticket(ok)
    cases = {
        "not json": "nonsense",
        "no ticket": {"type": "auth"},
        "unknown ticket": {"type": "auth", "ticket": "x" * 43},
        "ticket of the wrong type": {"type": "auth", "ticket": 5},
        "a message first": {"type": "message", "text": "hi", "ticket": ticket(ok)},
        "an access token": {"type": "auth", "ticket": security.create_access_token(ok)},
        "oversized": {"type": "auth", "ticket": ticket(ok), "pad": "x" * 300},
        "deactivated": {"type": "auth", "ticket": ticket(gone)},
        "pending": {"type": "auth", "ticket": ticket(pending)},
    }
    for name, frame in cases.items():
        assert auth_refused(client, frame) == 1008, name
    ok.token_version += 1  # logout or deactivation between issue and use
    db.commit()
    assert auth_refused(client, {"type": "auth", "ticket": stale}) == 1008
    assert saved(db) == 0


def test_a_ticket_works_once(client, pair):
    frame = {"type": "auth", "ticket": ticket(pair[0])}
    with client.websocket_connect(WS, headers=headers()) as first:
        first.send_json(frame)
        assert first.receive_json() == {"type": "ready"}
        assert auth_refused(client, frame) == 1008  # while the first socket is open
    assert auth_refused(client, frame) == 1008  # and after it has closed


def test_a_ticket_expires_after_thirty_seconds(client, pair, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ticket_store, "_clock", lambda: now[0])
    early, late = ticket(pair[0]), ticket(pair[0])
    now[0] = 1000.0 + TICKET_TTL_SECONDS - 0.1
    with client.websocket_connect(WS, headers=headers()) as ws:
        ws.send_json({"type": "auth", "ticket": early})
        assert ws.receive_json() == {"type": "ready"}
    now[0] = 1000.0 + TICKET_TTL_SECONDS
    assert auth_refused(client, {"type": "auth", "ticket": late}) == 1008


def test_a_ticket_cannot_outlive_its_session(client, pair):
    assert auth_refused(client, {"type": "auth", "ticket": ticket(pair[0], expires_in=-1)}) == 4401


def test_cookies_and_the_query_string_do_not_authenticate(client, pair, monkeypatch):
    """SEC-061."""
    monkeypatch.setattr(chat_ws, "AUTH_TIMEOUT_SECONDS", 0.2)
    token = security.create_access_token(pair[0])
    with_cookie = {**headers(), "cookie": f"access_token={token}"}
    for url in (WS, f"{WS}?ticket={ticket(pair[0])}", f"{WS}?access_token={token}"):
        with client.websocket_connect(url, headers=with_cookie) as ws:
            assert closed_with(ws) == 1008, url  # silent until it times out


def test_sockets_waiting_to_authenticate_are_limited(client, pair, monkeypatch):
    monkeypatch.setattr(chat_ws, "MAX_PENDING_SOCKETS", 1)
    with client.websocket_connect(WS, headers=headers()):
        assert refused(client, headers()) == 1013
    with connect(client, pair[0]) as ws:  # the slot was released
        say(ws, "hi")
        assert ws.receive_json()["text"] == "hi"


def test_tickets_per_user_are_limited():
    store = TicketStore()
    session = SocketSession(uuid.uuid4(), 0, datetime.now(UTC))
    other = store.issue(SocketSession(uuid.uuid4(), 0, datetime.now(UTC)))
    issued = [store.issue(session) for _ in range(MAX_PER_USER + 1)]
    assert store.redeem(issued[0]) is None
    assert all(store.redeem(t) == session for t in issued[1:])
    assert store.redeem(other) is not None


def test_ticket_endpoint_needs_a_session_and_csrf(client, client_for, csrf, pair):
    url = "/api/v1/chat/ws-ticket"
    assert client.post(url, headers=csrf).status_code == 401
    http = client_for("a@example.com")
    for bad in ({}, {"Origin": csrf["Origin"]}, {**csrf, "Origin": "https://evil.example"}):
        response = http.post(url, headers=bad)
        assert response.status_code == 403 and response.json()["code"] == "csrf_rejected"
    response = http.post(url, headers=csrf)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["expires_in"] == 30
    assert http.cookies.get("access_token") not in response.text
    with client.websocket_connect(WS, headers=headers()) as ws:
        ws.send_json({"type": "auth", "ticket": response.json()["ticket"]})
        assert ws.receive_json() == {"type": "ready"}
        say(ws, "from a real ticket")
        assert ws.receive_json()["sender_name"] == "Asha"


def test_origin_is_checked(client, pair):
    """SEC-062, AC-010."""
    good = settings.cors_origins[0]
    for origin in ("https://evil.example", good + ".evil.example", good + "/", "null"):
        assert refused(client, headers(origin=origin)) == 1008, origin
    assert refused(client, {}) == 1008
    with connect(client, pair[0], origin=good) as ws:
        say(ws, "hi")
        assert ws.receive_json()["text"] == "hi"


# --- expiry and deactivation ----------------------------------------------------------------


def test_socket_closes_when_its_access_token_expires(client, pair):
    """OQ-49, SEC-063: the other socket, with a longer-lived token, stays open."""
    asha, bilal = pair
    with connect(client, bilal) as b:
        with connect(client, asha, expires_in=3) as a:
            assert closed_with(a) == 4401
        say(b, "still here")
        assert b.receive_json()["text"] == "still here"


def test_deactivation_closes_the_users_open_sockets(client, client_for, csrf, make_user, pair):
    """CHAT-007, SEC-063: through the real sync route, from another thread."""
    asha, bilal = pair
    make_user("boss@example.com", role="admin")
    admin = client_for("boss@example.com")
    with connect(client, asha) as a, \
            connect(client, bilal) as tab1, \
            connect(client, bilal) as tab2:
        response = admin.post(f"/api/v1/users/{bilal.id}/deactivate", headers=csrf)
        assert response.status_code == 200, response.text
        assert closed_with(tab1) == 4403 and closed_with(tab2) == 4403
        say(a, "after")
        assert a.receive_json()["text"] == "after"
    assert auth_refused(client, {"type": "auth", "ticket": ticket(bilal)}) == 1008


def test_a_revoked_token_cannot_send_on_an_open_socket(client, db, pair):
    """Logout or a change made outside this process (owner CLI) bumps token_version."""
    asha, _ = pair
    with connect(client, asha) as ws:
        asha.token_version += 1
        db.commit()
        say(ws, "too late")
        assert closed_with(ws) == 4401
    assert saved(db) == 0


# --- unread ---------------------------------------------------------------------------------


def test_unread_count_and_mark_read(client_for, csrf, db, pair, add_message):
    """AC-053, CHAT-008/009, OQ-60: others' messages after the read time only."""
    asha, bilal = pair
    read_at = datetime.now(UTC) - timedelta(hours=1)
    asha.last_chat_read_at = read_at
    db.commit()
    add_message(bilal, "old", at=read_at - timedelta(minutes=1))
    add_message(bilal, "exactly at", at=read_at)
    add_message(bilal, "new 1", at=read_at + timedelta(minutes=1))
    add_message(asha, "my own", at=read_at + timedelta(minutes=2))
    add_message(bilal, "new 2", at=read_at + timedelta(minutes=3))
    http = client_for("a@example.com")
    assert http.get("/api/v1/chat/unread-count").json() == 2
    assert http.get("/api/v1/chat/messages").status_code == 200
    assert http.get("/api/v1/chat/unread-count").json() == 2  # reading history does not mark
    assert http.post("/api/v1/chat/read", headers=csrf).json() == 0
    assert http.get("/api/v1/chat/unread-count").json() == 0
    add_message(bilal, "later", at=datetime.now(UTC) + timedelta(minutes=1))
    assert http.get("/api/v1/chat/unread-count").json() == 1


def test_mark_read_needs_the_csrf_header(client_for, pair):
    response = client_for("a@example.com").post("/api/v1/chat/read")
    assert response.status_code == 403 and response.json()["code"] == "csrf_rejected"


def test_new_account_starts_with_nothing_unread(client, client_for, csrf, db, pair, add_message):
    """OQ-60, D-17: activation sets `last_chat_read_at`."""
    add_message(pair[0], "history", at=datetime.now(UTC) - timedelta(days=1))
    invitation = invitation_service.invite(db, "New", "new@example.com")
    response = client.post(
        "/api/v1/auth/accept-invitation",
        json={"token": invitation.token, "password": "correct-horse-battery"}, headers=csrf,
    )
    assert response.status_code == 200, response.text
    assert client_for("new@example.com").get("/api/v1/chat/unread-count").json() == 0


def test_null_read_time_counts_all_of_others(db, pair, add_message):
    asha, bilal = pair
    add_message(bilal, "one")
    add_message(asha, "mine")
    assert asha.last_chat_read_at is None
    assert chat_service.unread_count(db, asha) == 1
