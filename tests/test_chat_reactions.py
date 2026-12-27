"""Reactions on chat messages."""

import uuid

import pytest

from app.models.chat_message import ChatMessage


@pytest.fixture()
def room(db, make_user, client_for):
    author = make_user("asha@example.com", name="Asha")
    make_user("bilal@example.com", name="Bilal")
    message = ChatMessage(sender_id=author.id, message="hello")
    db.add(message)
    db.commit()
    return (
        f"/api/v1/chat/messages/{message.id}/reaction",
        client_for("asha@example.com"),
        client_for("bilal@example.com"),
    )


def reactions(response):
    assert response.status_code == 200, response.text
    return sorted((r["user_name"], r["emoji"]) for r in response.json())


def test_one_reaction_per_user_replace_and_remove(room, csrf):
    url, asha, bilal = room
    react = lambda c, emoji: c.post(url, json={"emoji": emoji}, headers=csrf)  # noqa: E731
    assert reactions(react(asha, "👍")) == [("Asha", "👍")]
    assert reactions(react(bilal, "😂")) == [("Asha", "👍"), ("Bilal", "😂")]
    assert reactions(react(asha, "❤️")) == [("Asha", "❤️"), ("Bilal", "😂")]
    history = bilal.get("/api/v1/chat/messages").json()["items"][0]["reactions"]
    assert sorted(r["emoji"] for r in history) == sorted(["❤️", "😂"])
    assert reactions(react(asha, None)) == [("Bilal", "😂")]
    assert reactions(react(asha, None)) == [("Bilal", "😂")]


def test_rejects_unknown_emoji_message_and_missing_csrf(room, csrf):
    url, asha, _ = room
    assert asha.post(url, json={"emoji": "nope"}, headers=csrf).status_code == 422
    missing = f"/api/v1/chat/messages/{uuid.uuid4()}/reaction"
    assert asha.post(missing, json={"emoji": "👍"}, headers=csrf).status_code == 404
    assert asha.post(url, json={"emoji": "👍"}).status_code == 403
