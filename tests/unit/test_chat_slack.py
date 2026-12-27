# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Slack over Socket Mode, against a stand-in Slack on loopback: no real workspace is touched."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any, List

import pytest

from anka.cli import language
from anka.cli.chat_rules import GROUP, Held
from anka.cli.chat_slack import SlackLink, valid_tokens
from anka.cli.chat_team import Bridge, ChatError
from tests.chat_fakes import JsonFake, WsFake

APP_TOKEN = "xapp-" + "1-A0TEST-1234567890-abcdefghijklmnop"
BOT_TOKEN = "xoxb-" + "1234567890-abcdefghijklmnopqrstuvwx"
OWNER = "U_OWNER"
MEMBER = "U_MEMBER"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    yield folder
    language.use("en")


def fake_slack(socket_url: str, bot_user: str = "U_BOT", refuse_post: bool = False) -> JsonFake:
    def routes(method: str, path: str, headers: dict, body: Any):
        if path == "/auth.test":
            return 200, {"ok": True, "user_id": bot_user}
        if path == "/apps.connections.open":
            return 200, {"ok": True, "url": socket_url}
        if path == "/chat.postMessage":
            if refuse_post:
                return 200, {"ok": False, "error": "channel_not_found"}
            return 200, {"ok": True}
        return 404, {"ok": False, "error": "unknown_method"}

    return JsonFake(routes)


def link_to(fake: JsonFake, **kwargs) -> SlackLink:
    return SlackLink(
        APP_TOKEN, BOT_TOKEN, base=fake.base, local_test=True, sleep=lambda seconds: None, **kwargs
    )


def event(
    kind: str, channel: str, user: str, text: str, ts: str, channel_type: str = "", **extra
) -> dict:
    body = {"type": kind, "channel": channel, "user": user, "text": text, "ts": ts}
    if channel_type:
        body["channel_type"] = channel_type
    body.update(extra)
    return {"type": "events_api", "envelope_id": f"env-{ts}", "payload": {"event": body}}


def run_socket(events: List[dict]):
    """A stand-in Socket Mode server: hello, then the envelopes, reading each acknowledgement."""
    acks: List[dict] = []

    def script(conn, number):
        conn.send_json({"type": "hello"})
        for item in events:
            conn.send_json(item)
            acks.append(conn.read_json())
        conn.send_json({"type": "disconnect", "reason": "refresh_requested"})

    return WsFake(script), acks


class _Desk:
    def answer(self, text: str) -> str:
        return f"desk: {text}"


def test_the_tokens_have_their_shape():
    assert valid_tokens(APP_TOKEN, BOT_TOKEN)
    assert not valid_tokens(BOT_TOKEN, APP_TOKEN)  # Swapped: refused.
    assert not valid_tokens("xapp-short", BOT_TOKEN)


def test_check_reads_the_bot_and_opens_a_connection(tmp_path):
    ws = WsFake(lambda conn, number: None)
    fake = fake_slack(ws.url)
    try:
        assert link_to(fake).check() == "U_BOT"
        auth = [call for call in fake.calls if call[1] == "/auth.test"][0]
        assert auth[2]["authorization"] == f"Bearer {BOT_TOKEN}"
    finally:
        fake.stop()
        ws.stop()


def test_an_error_names_the_reason_and_never_the_token(tmp_path):
    fake = JsonFake(
        lambda method, path, headers, body: (200, {"ok": False, "error": "invalid_auth"})
    )
    try:
        with pytest.raises(ChatError) as caught:
            link_to(fake).check()
        assert "invalid_auth" in str(caught.value)
        assert BOT_TOKEN not in str(caught.value) and APP_TOKEN not in str(caught.value)
    finally:
        fake.stop()


def test_an_address_that_is_not_slacks_is_refused(tmp_path):
    fake = fake_slack("wss://evil.example.com/socket")
    try:
        with pytest.raises(ChatError):
            link_to(fake)._open_url()
    finally:
        fake.stop()


def test_a_redirect_is_refused_not_followed(tmp_path):
    seen = []

    def routes(method, path, headers, body):
        seen.append(path)
        return 302, {}

    fake = JsonFake(routes)
    try:
        with pytest.raises(ChatError):
            link_to(fake).check()
        assert seen == ["/auth.test"]
    finally:
        fake.stop()


def test_a_channel_mention_is_held_and_answered_in_its_thread(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    ws = WsFake(lambda conn, number: None)
    fake = fake_slack(ws.url)
    link = link_to(fake)
    link._bot_id = "U_BOT"
    try:
        msg = link.message_of(
            event("app_mention", "C7", MEMBER, "<@U_BOT> run the lint check", "1.2")["payload"][
                "event"
            ]
        )
        assert msg.place == GROUP and msg.mention and msg.text == "run the lint check"
        assert msg.thread == "1.2"
        bridge = Bridge("slack", workspace, OWNER, [MEMBER], Held(workspace / "held.json"), _Desk())
        reply = bridge.handle(msg)
        assert "Held for the owner's yes" in reply
        assert bridge.held.items()[0]["text"] == "run the lint check"
    finally:
        fake.stop()
        ws.stop()


def _ev(envelope: dict):
    """The event inside a Socket Mode envelope."""
    return envelope["payload"]["event"]


def test_bots_edits_and_own_posts_are_not_work(tmp_path):
    link = link_to(JsonFake(lambda *args: (200, {})))
    link._bot_id = "U_BOT"
    bot_post = event("message", "D1", OWNER, "hi", "1", "im", bot_id="B1")
    edit = event("message", "D1", OWNER, "hi", "2", "im", subtype="message_changed")
    own = event("message", "D1", "U_BOT", "hi", "3", "im")
    human = event("message", "D1", OWNER, "status", "4", "im")
    assert link.message_of(_ev(bot_post)) is None
    assert link.message_of(_ev(edit)) is None
    assert link.message_of(_ev(own)) is None
    assert link.message_of(_ev(human)) is not None  # The same shape, from a person, is work.
    assert link.message_of({"type": "reaction_added"}) is None


def test_the_owner_in_private_gets_the_status_back(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    ws, acks = run_socket([event("message", "D_OWNER", OWNER, "status", "10.1", "im")])
    fake = fake_slack(ws.url)
    link = link_to(fake)
    stop_after = {"posts": 0}

    bridge = Bridge("slack", workspace, OWNER, [], Held(workspace / "held.json"), _Desk())

    def handler(msg):
        reply = bridge.handle(msg)
        if reply:
            link.send(msg.conversation, reply, msg.thread)
            stop_after["posts"] += 1

    try:
        link._bot_id = "U_BOT"
        link.listen(handler, lambda: stop_after["posts"] >= 1)
        posts = [call for call in fake.calls if call[1] == "/chat.postMessage"]
        assert posts and posts[0][3]["channel"] == "D_OWNER"
        assert posts[0][3]["text"] == "desk: status"
        assert acks == [{"envelope_id": "env-10.1"}]  # Acknowledged before the answer.
    finally:
        fake.stop()
        ws.stop()


def test_a_repeated_event_is_answered_once(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    once = event("message", "D_OWNER", OWNER, "status", "11.1", "im")
    ws, acks = run_socket([once, once])
    fake = fake_slack(ws.url)
    link = link_to(fake)
    link._bot_id = "U_BOT"
    handled, pauses = [], []
    # Bounded: when the acknowledgements are missing the test fails, it does not reconnect for ever.
    link._sleep = lambda seconds: pauses.append(seconds)
    try:
        link.listen(lambda msg: handled.append(msg), lambda: len(acks) >= 2 or len(pauses) > 3)
        assert len(handled) == 1
        assert len(acks) == 2  # Both were acknowledged, so Slack stops sending them.
    finally:
        fake.stop()
        ws.stop()


def test_a_wrong_post_is_said_without_the_token(tmp_path):
    fake = fake_slack("ws://127.0.0.1:9/", refuse_post=True)
    try:
        with pytest.raises(ChatError) as caught:
            link_to(fake).send("C1", "hi")
        assert "channel_not_found" in str(caught.value)
        assert BOT_TOKEN not in str(caught.value)
    finally:
        fake.stop()


def test_a_socket_that_fails_is_reopened_not_crashed(tmp_path):
    attempts = []

    closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    closed.bind(("127.0.0.1", 0))
    nobody = f"ws://127.0.0.1:{closed.getsockname()[1]}/"
    closed.close()  # A port with nobody listening: the connection is refused.

    def routes(method, path, headers, body):
        if path == "/apps.connections.open":
            attempts.append(path)
            return 200, {"ok": True, "url": nobody}
        return 200, {"ok": True}

    fake = JsonFake(routes)
    rounds = {"n": 0}

    def stop():
        rounds["n"] += 1
        return rounds["n"] > 2

    try:
        link_to(fake).listen(lambda msg: None, stop)
        assert len(attempts) >= 2
    finally:
        fake.stop()


def test_the_address_of_slack_is_fixed_away_from_loopback():
    with pytest.raises(ValueError):
        SlackLink(APP_TOKEN, BOT_TOKEN, base="http://example.com")


def test_a_slack_file_is_an_attachment_and_only_slacks_own_hosts_are_fetched(tmp_path):
    from anka.cli.chat_team import Attachment, ChatError

    link = link_to(JsonFake(lambda *args: (200, {})))
    link._bot_id = "U_BOT"
    item = _ev(event("message", "D1", OWNER, "read this", "1", "im"))
    item["files"] = [
        {
            "name": "plan.pdf",
            "url_private_download": "https://files.slack.com/files/plan.pdf",
            "size": 12,
            "mimetype": "application/pdf",
        }
    ]
    msg = link.message_of(item)
    assert msg.attachments == (
        Attachment("plan.pdf", "https://files.slack.com/files/plan.pdf", 12, "application/pdf"),
    )
    for url in ("https://evil.example/plan.pdf", "http://files.slack.com/x"):
        try:
            link.fetch(Attachment("plan.pdf", url, 12, ""))
        except ChatError:
            continue
        raise AssertionError("a file from another host was fetched: " + url)
