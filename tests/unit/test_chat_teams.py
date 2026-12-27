# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Microsoft Teams: the workflow link (news), the outgoing webhook (HMAC) and what each may do."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

import pytest

from anka.cli import chat_team, chat_teams, language
from anka.cli.chat_teams import TeamsError, handle_call, hmac_ok, post_card, valid_link

KEY = base64.b64encode(b"teams-test-security-token").decode("ascii")
OWNER_ID = "aad-owner-1"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    yield folder
    language.use("en")


class Keys:
    """CredentialManager stand-in: the tests keep secrets in memory only."""

    store: Dict[str, str] = {}

    def __init__(self) -> None:
        pass

    def get_key(self, name: str) -> str:
        return Keys.store.get(name, "")

    def set_key(self, name: str, value: str) -> None:
        Keys.store[name] = value


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    Keys.store = {}
    monkeypatch.setattr(chat_teams, "CredentialManager", Keys)
    yield Keys


def test_only_https_to_a_microsoft_workflow_host_is_a_link():
    assert valid_link(
        "https://prod-12.westeurope.logic.azure.com:443/workflows/abc/triggers/manual"
    )
    assert valid_link("https://example.logic.azure.com/workflows/abc")
    assert not valid_link("http://prod.logic.azure.com/workflows/abc")  # Not https.
    assert not valid_link("https://logic.azure.com.evil.example/workflows/abc")  # A look-alike.
    assert not valid_link("https://evil.example/logic.azure.com/workflows/abc")
    assert not valid_link("https://user:pw@prod.logic.azure.com/workflows/abc")  # A user name.
    assert not valid_link("https://prod.logic.azure.com:8443/workflows/abc")  # Another port.
    assert not valid_link("https://prod.logic.azure.com")  # No path.


def test_a_link_that_is_not_a_teams_link_is_refused_before_any_call(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("no call may be made")

    monkeypatch.setattr(urllib.request, "build_opener", fail)
    with pytest.raises(TeamsError) as caught:
        post_card("https://evil.example/hook", "news")
    assert "https://evil.example" not in str(caught.value)


def test_a_redirect_is_not_followed(tmp_path):
    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        opener = urllib.request.build_opener(chat_teams._NoRedirect)
        with pytest.raises(urllib.error.HTTPError) as caught:
            opener.open(
                urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}/", data=b"{}", method="POST"
                ),
                timeout=5,
            )
        assert caught.value.code == 302  # Seen, and not followed.
    finally:
        server.shutdown()


def test_the_card_is_plain_and_length_limited():
    data = chat_teams.card("<b>bold</b> " + "x" * 9000)
    body = data["attachments"][0]["content"]["body"][0]
    assert body["type"] == "TextBlock" and len(body["text"]) == chat_teams.MAX_CARD_TEXT
    assert data["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"


def test_the_hmac_is_the_teams_one_and_compared_in_full():
    body = b'{"type":"message","text":"status"}'
    good = base64.b64encode(hmac.new(base64.b64decode(KEY), body, hashlib.sha256).digest()).decode()
    assert hmac_ok(f"HMAC {good}", body, KEY)
    assert not hmac_ok(f"HMAC {good}", body + b" ", KEY)  # The body changed.
    assert not hmac_ok(f"HMAC {good[:-2]}xx", body, KEY)
    assert not hmac_ok(good, body, KEY)  # Without the scheme word.
    assert not hmac_ok(f"Basic {good}", body, KEY)
    assert not hmac_ok(f"HMAC {good}", body, "not base64!!")


def test_a_call_without_a_valid_signature_is_refused_before_anything_is_read():
    called: List[Any] = []
    body = b'{"type":"message","text":"stop"}'
    status, payload = handle_call(
        {"Authorization": "HMAC nope"}, body, lambda d: called.append(d), KEY
    )
    assert status == 401 and called == []
    status, payload = handle_call({}, body, lambda d: called.append(d), "")
    assert status == 401 and called == []  # No token: Teams is not connected for calls.


def test_a_signed_call_gets_the_shared_answer_in_the_teams_form():
    body = json.dumps({"type": "message", "text": "status"}).encode()
    sig = base64.b64encode(hmac.new(base64.b64decode(KEY), body, hashlib.sha256).digest()).decode()
    status, payload = handle_call(
        {"Authorization": f"HMAC {sig}"}, body, lambda d: "All quiet.", KEY
    )
    assert status == 200 and payload == {"type": "message", "text": "All quiet."}


def test_a_call_that_is_not_a_message_gets_an_empty_answer():
    body = json.dumps({"type": "conversationUpdate"}).encode()
    sig = base64.b64encode(hmac.new(base64.b64decode(KEY), body, hashlib.sha256).digest()).decode()
    status, payload = handle_call({"Authorization": f"HMAC {sig}"}, body, lambda d: "never", KEY)
    assert status == 200 and payload["text"] == ""


def test_the_setup_saves_only_a_teams_link_and_asks_for_the_rest(home, keys, tmp_path):
    echoed: List[str] = []
    answers = iter(["https://evil.example/hook"])
    assert (
        chat_teams.setup_teams(echoed.append, lambda q: next(answers), lambda q: "", tmp_path) == 1
    )
    assert keys.store == {}  # Nothing saved for a wrong link.

    answers = iter(["https://prod.logic.azure.com/workflows/abc", KEY])
    assert (
        chat_teams.setup_teams(echoed.append, lambda q: next(answers), lambda q: OWNER_ID, tmp_path)
        == 0
    )
    assert keys.store[chat_teams.SERVICE] == "https://prod.logic.azure.com/workflows/abc"
    assert keys.store[chat_teams.OUTGOING_SERVICE] == KEY
    state = chat_team.load_state("teams")
    assert state["owner"] == OWNER_ID and state["dm"] == "workflow"


def test_a_member_of_teams_asks_for_work_and_it_is_held_for_the_owner(home, keys, tmp_path):
    from anka.cli.chat_rules import Held, held_path

    chat_team.save_state(
        "teams",
        {
            "owner": OWNER_ID,
            "members": ["aad-member-2"],
            "dm": "workflow",
            "approvals": False,
            "workspace": str(tmp_path),
        },
    )
    reply = chat_teams.teams_reply(
        {
            "type": "message",
            "text": "<at>Anka</at> fix the login page",
            "from": {"aadObjectId": "aad-member-2", "name": "Kim"},
            "conversation": {"id": "19:chan"},
        }
    )
    assert reply.startswith("Held for the owner's yes")
    assert Held(held_path()).items()[0]["text"] == "fix the login page"


def test_a_stranger_gets_no_answer_from_teams(home, keys, tmp_path):
    chat_team.save_state(
        "teams",
        {
            "owner": OWNER_ID,
            "members": [],
            "dm": "workflow",
            "approvals": False,
            "workspace": str(tmp_path),
        },
    )
    reply = chat_teams.teams_reply(
        {
            "type": "message",
            "text": "<at>Anka</at> status",
            "from": {"aadObjectId": "aad-x"},
            "conversation": {"id": "c"},
        }
    )
    assert reply == ""


def test_news_is_posted_to_the_workflow_link_only(monkeypatch, keys):
    sent: List[str] = []
    monkeypatch.setattr(chat_teams, "post_card", lambda url, text: sent.append(url + "|" + text))
    chat_teams.TeamsLink("https://prod.logic.azure.com/workflows/abc").send(
        "workflow", "Finished: x."
    )
    assert sent == ["https://prod.logic.azure.com/workflows/abc|Finished: x."]


def test_the_web_call_door_answers_a_signed_teams_call_and_refuses_an_unsigned_one(tmp_path):
    from http.client import HTTPConnection

    from anka.cli import webcall

    chat_team.save_state(
        "teams",
        {
            "owner": OWNER_ID,
            "members": [],
            "dm": "workflow",
            "approvals": False,
            "workspace": str(tmp_path),
        },
    )
    Keys.store[chat_teams.OUTGOING_SERVICE] = KEY
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), webcall.make_handler(webcall.State(tmp_path, lambda: 1.0), tmp_path)
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    body = json.dumps(
        {
            "type": "message",
            "text": "<at>Anka</at> status",
            "from": {"aadObjectId": OWNER_ID},
            "conversation": {"id": "c"},
        }
    ).encode()
    good = base64.b64encode(hmac.new(base64.b64decode(KEY), body, hashlib.sha256).digest()).decode()
    try:
        for headers, expected in (({}, 401), ({"Authorization": f"HMAC {good}"}, 200)):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request(
                "POST",
                "/teams",
                body=body,
                headers=dict(headers, **{"Content-Length": str(len(body))}),
            )
            response = connection.getresponse()
            assert response.status == expected
            response.read()
            connection.close()
    finally:
        server.shutdown()


def test_a_sender_with_only_the_id_field_is_nobody(home, keys, tmp_path):
    chat_team.save_state(
        "teams",
        {
            "owner": OWNER_ID,
            "members": [],
            "dm": "workflow",
            "approvals": False,
            "workspace": str(tmp_path),
        },
    )
    reply = chat_teams.teams_reply(
        {
            "type": "message",
            "text": "<at>Anka</at> status",
            "from": {"id": OWNER_ID, "name": "Owner"},
            "conversation": {"id": "c"},
        }
    )
    assert reply == ""  # The fallback to "id" is gone: only the aadObjectId counts.


def test_a_token_without_an_owner_id_is_refused_and_nothing_is_saved(home, keys, tmp_path):
    answers = {
        "link": "https://prod.logic.azure.com/workflows/abc",
        "owner": "",
        "token": KEY,
    }

    def secret(question):
        return (
            answers["link"]
            if "link" in question.lower() or "workflow" in question.lower()
            else answers["token"]
        )

    echoed: List[str] = []
    code = chat_teams.setup_teams(echoed.append, secret, lambda q: answers["owner"], tmp_path)
    assert code == 1
    assert keys.store == {}
    assert echoed and "Nothing was saved" in echoed[0]


def test_the_owner_id_is_asked_in_view_and_the_token_hidden(home, keys, tmp_path):
    asked_hidden: List[str] = []
    asked_visible: List[str] = []

    def secret(question):
        asked_hidden.append(question)
        return "https://prod.logic.azure.com/workflows/abc" if len(asked_hidden) == 1 else KEY

    def ask(question):
        asked_visible.append(question)
        return OWNER_ID

    assert chat_teams.setup_teams(lambda line: None, secret, ask, tmp_path) == 0
    assert len(asked_visible) == 1 and "aadObjectId" in asked_visible[0]
    assert all("aadObjectId" not in q for q in asked_hidden)  # The owner's id is not hidden.
