# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Discord over the gateway, against a stand-in gateway and REST server on loopback."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List

import pytest

from anka.cli import language
from anka.cli.chat_discord import INTENTS, DiscordLink, valid_token
from anka.cli.chat_rules import GROUP, Held
from anka.cli.chat_team import Bridge, ChatError
from tests.chat_fakes import JsonFake, WsFake

TOKEN = "MTIzNDU2Nzg5MC.abcdef.ghijklmnopqrstuvwxyz0123456789"
OWNER = "111"
MEMBER = "222"
BOT = "999"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    yield folder
    language.use("en")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def rest(gateway: str, posts: List[Any]):
    def routes(method: str, path: str, headers: dict, body: Any):
        if path == "/api/v10/users/@me":
            return 200, {"id": BOT, "username": "anka"}
        if path == "/api/v10/gateway/bot":
            return 200, {"url": gateway}
        if path.startswith("/api/v10/channels/") and method == "POST":
            posts.append((path, body, headers))
            return 200, {"id": "m-out"}
        return 404, {"message": "unknown"}

    return JsonFake(routes)


def message(
    mid: str, author: str, channel: str, content: str, guild: str = "", mentions=(), bot=False
):
    item = {
        "id": mid,
        "channel_id": channel,
        "content": content,
        "author": {"id": author, "username": "ali", "bot": bot},
        "mentions": [{"id": m} for m in mentions],
        "attachments": [],
    }
    if guild:
        item["guild_id"] = guild
    return {"op": 0, "t": "MESSAGE_CREATE", "s": 2, "d": item}


def test_the_token_has_its_shape():
    assert valid_token(TOKEN)
    assert not valid_token("short token")


def test_identify_asks_for_the_message_intents_once():
    identify = {}

    def script(conn, number):
        conn.send_json({"op": 10, "d": {"heartbeat_interval": 45000}})
        identify["payload"] = conn.read_json()

    ws = WsFake(script)
    posts: List[Any] = []
    fake = rest(ws.url.rstrip("/"), posts)
    link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True, sleep=lambda s: None)
    try:
        link.listen(lambda msg: None, lambda: "payload" in identify)
        payload = identify["payload"]
        assert payload["op"] == 2
        assert payload["d"]["token"] == TOKEN
        assert payload["d"]["intents"] == INTENTS
    finally:
        fake.stop()
        ws.stop()


def test_a_heartbeat_is_sent_when_the_interval_is_due():
    clock = Clock()
    got = {}

    def script(conn, number):
        conn.send_json({"op": 10, "d": {"heartbeat_interval": 45000}})
        conn.read_json()  # Identify.
        clock.now = 100.0  # Past the interval.
        conn.send_json({"op": 0, "t": "READY", "s": 7, "d": {"user": {"id": BOT}}})
        beat = conn.read_json()
        if beat["d"] is None:  # It was due before the message was read: the next one counts.
            clock.now = 200.0
            beat = conn.read_json()
        got["beat"] = beat

    ws = WsFake(script)
    posts: List[Any] = []
    fake = rest(ws.url.rstrip("/"), posts)
    link = DiscordLink(
        TOKEN, base=fake.base + "/api/v10", local_test=True, clock=clock, sleep=lambda s: None
    )
    try:
        link.listen(lambda msg: None, lambda: "beat" in got)
        assert got["beat"] == {"op": 1, "d": 7}  # The last sequence number is sent back.
    finally:
        fake.stop()
        ws.stop()


def test_the_owner_in_a_private_chat_gets_the_answer_in_that_chat(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    posts: List[Any] = []
    done = {"n": 0}

    def script(conn, number):
        conn.send_json({"op": 10, "d": {"heartbeat_interval": 45000}})
        conn.read_json()
        conn.send_json({"op": 0, "t": "READY", "s": 1, "d": {"user": {"id": BOT}}})
        conn.send_json(message("m1", OWNER, "dm-1", "status"))

    ws = WsFake(script)
    fake = rest(ws.url.rstrip("/"), posts)
    link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True, sleep=lambda s: None)

    class Desk:
        def answer(self, text):
            return f"desk: {text}"

    bridge = Bridge("discord", workspace, OWNER, [], Held(workspace / "held.json"), Desk())

    def handler(msg):
        reply = bridge.handle(msg)
        if reply:
            link.send(msg.conversation, reply, msg.thread)
            done["n"] += 1

    try:
        link.listen(handler, lambda: done["n"] >= 1)
        assert posts[0][0] == "/api/v10/channels/dm-1/messages"
        assert posts[0][1] == {"content": "desk: status"}
        assert posts[0][2]["authorization"] == f"Bot {TOKEN}"
    finally:
        fake.stop()
        ws.stop()


def test_a_server_mention_from_a_member_is_held_and_replied_to_in_thread(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    posts: List[Any] = []
    done = {"n": 0}

    def script(conn, number):
        conn.send_json({"op": 10, "d": {"heartbeat_interval": 45000}})
        conn.read_json()
        conn.send_json({"op": 0, "t": "READY", "s": 1, "d": {"user": {"id": BOT}}})
        conn.send_json(
            message("m5", MEMBER, "chan-9", f"<@{BOT}> lint the parser", guild="g1", mentions=[BOT])
        )

    ws = WsFake(script)
    fake = rest(ws.url.rstrip("/"), posts)
    link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True, sleep=lambda s: None)
    bridge = Bridge("discord", workspace, OWNER, [MEMBER], Held(workspace / "held.json"), None)

    def handler(msg):
        assert msg.place == GROUP and msg.text == "lint the parser"
        reply = bridge.handle(msg)
        link.send(msg.conversation, reply, msg.thread)
        done["n"] += 1

    try:
        link.listen(handler, lambda: done["n"] >= 1)
        assert bridge.held.items()[0]["text"] == "lint the parser"
        assert posts[0][1]["message_reference"] == {"message_id": "m5", "fail_if_not_exists": False}
        assert "Held for the owner's yes" in posts[0][1]["content"]
    finally:
        fake.stop()
        ws.stop()


def test_bots_and_repeated_messages_are_not_answered_twice(tmp_path):
    link = DiscordLink(TOKEN, base="https://discord.com/api/v10")
    link._bot_id = BOT
    assert link.message_of(message("m1", "444", "c", "x", bot=True)["d"]) is None
    first = link.message_of(message("m2", OWNER, "dm-1", "status")["d"])
    second = link.message_of(message("m2", OWNER, "dm-1", "status")["d"])
    assert first is not None and second is None
    assert link.message_of(message("m3", BOT, "dm-1", "self")["d"]) is None


def test_discord_refusing_a_post_says_the_status_and_not_the_token(tmp_path):
    fake = JsonFake(lambda method, path, headers, body: (403, {"message": "Missing Access"}))
    link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True)
    try:
        with pytest.raises(ChatError) as caught:
            link.send("c1", "hi")
        assert "403" in str(caught.value)
        assert TOKEN not in str(caught.value)
    finally:
        fake.stop()


def test_discord_gives_an_address_that_is_not_its_own_and_is_refused():
    fake = JsonFake(lambda method, path, headers, body: (200, {"url": "wss://evil.example.com"}))
    link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True)
    try:
        with pytest.raises(ChatError):
            link._gateway()
    finally:
        fake.stop()


def test_a_discord_attachment_comes_from_the_cdn_only(tmp_path):
    from anka.cli.chat_team import Attachment, ChatError

    link = DiscordLink(
        TOKEN, base="http://127.0.0.1:9/api/v10", local_test=True, sleep=lambda s: None
    )
    item = message("m9", OWNER, "dm-9", "read this")["d"]
    item["attachments"] = [
        {
            "filename": "plan.pdf",
            "url": "https://cdn.discordapp.com/attachments/1/2/plan.pdf",
            "size": 12,
            "content_type": "application/pdf",
        }
    ]
    msg = link.message_of(item)
    assert msg.attachments == (
        Attachment(
            "plan.pdf", "https://cdn.discordapp.com/attachments/1/2/plan.pdf", 12, "application/pdf"
        ),
    )
    try:
        link.fetch(Attachment("plan.pdf", "https://evil.example/plan.pdf", 12, ""))
    except ChatError:
        return
    raise AssertionError("a file from another host was fetched")
