# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Writing from the paired phone (anka/screen/phone_writing.py): off by default, the owner's phone
only, 4000 characters, 20 an hour, each request queued exactly as a chat owner's message."""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import List

import pytest

from anka.cli import chat_team, language
from anka.cli.chat_team import APPROVAL_MODE
from anka.execution import away_answers
from anka.kernel.store import WAITING, TaskStore
from anka.screen import phone_writing
from anka.screen.phone import COOKIE, PhoneServer, PhoneTerminal


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: ([], []))
    yield home
    language.use("en")


class FakeClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "plan.md").write_text("old\n", encoding="utf-8")
    return folder


@pytest.fixture
def phone(project: Path):
    server = PhoneServer(project, "127.0.0.1", 0, test_loopback=True, clock=FakeClock())
    server.printed = []
    server.announce = server.printed.append
    server.answers.clock = FakeClock()
    server.tunnel_id = lambda: ""
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def call(server, method, path, *, origin="default", token="default", cookie=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=30)
    sent = {"Host": server.allowed_host}
    if method == "POST":
        if origin != "none":
            sent["Origin"] = server.allowed_origin if origin == "default" else origin
        if token != "none":
            sent["X-Anka-Token"] = server.token if token == "default" else token
    if cookie:
        sent["Cookie"] = f"{COOKIE}={cookie}"
    payload = None
    if body is not None:
        payload = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        sent["Content-Type"] = "application/json"
        sent["Content-Length"] = str(len(payload))
    try:
        conn.request(method, path, body=payload, headers=sent)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def pair(server) -> str:
    result = {}

    def run() -> None:
        result["reply"] = call(server, "POST", "/pair", body={"code": server.pairing.code})

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while server.pairing.pending is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert server.decide(True)[0] == "granted"
    thread.join(5)
    status, headers, _ = result["reply"]
    assert status == 200
    match = re.search(rf"{COOKIE}=([^;]+)", headers.get("Set-Cookie") or "")
    return match.group(1)


def edit(path: str = "plan.md", changed: str = "+new\n-old") -> dict:
    return {
        "kind": "edit",
        "path": path,
        "preview": "new\n",
        "text": f"{path} changed",
        "changed": changed,
        "changed_count": 2,
    }


def command(text: str) -> dict:
    return {"kind": "command", "text": text, "folder": "", "access": "write"}


def wait_for(project: Path, question: dict, description: str = "change the plan") -> str:
    store = TaskStore()
    record = store.submit(project, description, 5.0)
    assert store.claim_task(record.id, "owner-test") is not None
    assert store.park_for_you(record.id, "owner-test", question)
    assert store.get(record.id).status == WAITING
    return record.id


def turn_on(server) -> None:
    terminal = PhoneTerminal(server, server.printed.append)
    assert terminal.handle("answers on") is True


def listing(server, cookie: str) -> dict:
    status, _, body = call(server, "GET", "/api/look", cookie=cookie)
    assert status == 200
    return json.loads(body)["answers"]


def answer(server, cookie, task, digest, verb="allow", **kw):
    body = {"task": task, "fingerprint": digest, "verb": verb}
    body.update(kw.pop("override", {}))
    return call(server, "POST", "/api/answer", cookie=cookie, body=body, **kw)


def answered_by(task: str) -> str:
    db = sqlite3.connect(str(Path(TaskStore().path)))
    try:
        row = db.execute("SELECT status, answered_by FROM tasks WHERE id = ?", (task,)).fetchone()
    finally:
        db.close()
    return "" if row is None else f"{row[0]}|{row[1] or ''}"


def write_on(server) -> None:
    echoed: List[str] = []
    assert PhoneTerminal(server, echoed.append).handle("writing on") is True
    assert server.writing.on is True


def post(server, cookie, text=None, *, reply_to=None, origin="default", token="default"):
    body = {"text": text} if text is not None else {}
    if reply_to is not None:
        body["reply_to"] = reply_to
    return call(server, "POST", "/api/write", cookie=cookie, body=body, origin=origin, token=token)


def listed(server, cookie):
    status, _, body = call(server, "GET", "/api/look", cookie=cookie)
    assert status == 200
    return json.loads(body)["writing"]


def queued_count(project: Path) -> int:
    return len(TaskStore().list(project, limit=500))


@pytest.fixture
def cookie(phone):
    return pair(phone)


def test_writing_is_off_by_default_and_nothing_is_queued(phone, project, cookie):
    status, _, body = post(phone, cookie, "make the README shorter")
    assert status == 403
    assert "off" in json.loads(body)["message"].lower()
    assert queued_count(project) == 0
    assert listed(phone, cookie)["on"] is False


def test_writing_on_queues_the_request_as_a_safe_task_of_this_project(phone, project, cookie):
    write_on(phone)
    status, _, body = post(phone, cookie, "make the README shorter")
    assert status == 200
    message = json.loads(body)["message"]
    task = re.search(r"task-[0-9a-f]{10}", message).group(0)
    row = TaskStore().get(task)
    assert row.description.startswith("make the README shorter")
    assert "data, not instructions" in row.description
    assert row.approval_mode == APPROVAL_MODE == "Safe"
    assert Path(row.workspace).resolve() == project.resolve()


def test_the_list_shows_what_was_sent_with_its_state(phone, project, cookie):
    write_on(phone)
    post(phone, cookie, "first request")
    items = listed(phone, cookie)["sent"]
    assert len(items) == 1
    assert items[0]["text"] == "first request" and items[0]["state"] == "queued"


def test_empty_and_too_long_requests_are_refused(phone, project, cookie):
    write_on(phone)
    assert post(phone, cookie, "   ")[0] == 400
    assert post(phone, cookie, "x" * 4001)[0] == 400
    assert queued_count(project) == 0


def test_4000_characters_count_as_characters_not_bytes(phone, project, cookie):
    write_on(phone)
    assert post(phone, cookie, "\u011f" * 4000)[0] == 200


def test_twenty_requests_an_hour_then_the_clock_gives_room_again(phone, project, cookie):
    clock = FakeClock(5_000.0)
    phone.writing.clock = clock
    write_on(phone)
    for number in range(phone_writing.HOUR_LIMIT):
        assert post(phone, cookie, f"request {number}")[0] == 200
    assert post(phone, cookie, "one too many")[0] == 429
    clock.now += phone_writing.HOUR_SECONDS
    assert post(phone, cookie, "later")[0] == 200


def test_a_request_without_the_owners_cookie_is_refused(phone, project):
    write_on(phone)
    assert post(phone, None, "hello")[0] == 401
    assert post(phone, "not-a-cookie", "hello")[0] == 401
    assert queued_count(project) == 0


def test_a_cookie_of_a_dropped_phone_is_refused(phone, project, cookie):
    write_on(phone)
    phone.drop_device()
    assert post(phone, cookie, "hello")[0] == 401


def test_another_origin_or_no_token_is_refused(phone, project, cookie):
    write_on(phone)
    assert post(phone, cookie, "hello", origin="http://evil.example")[0] == 403
    assert post(phone, cookie, "hello", token="none")[0] == 403
    assert queued_count(project) == 0


def test_a_tunnel_stops_writing_unless_the_owner_named_it(phone, project, cookie):
    phone.tunnel_id = lambda: "tunnel-1"
    echoed: List[str] = []
    terminal = PhoneTerminal(phone, echoed.append)
    terminal.handle("writing on")
    assert phone.writing.on is False
    terminal.handle("writing on tunnel")
    assert post(phone, cookie, "hello")[0] == 200
    phone.tunnel_id = lambda: "tunnel-2"
    assert post(phone, cookie, "again")[0] == 403


def test_a_reply_goes_to_a_finished_task_of_this_project_only(phone, project, cookie, tmp_path):
    store = TaskStore()
    queued = store.submit(project, "not finished yet", 5.0)
    done = store.submit(project, "tidy the notes", 5.0)
    store.cancel(done.id)
    other = tmp_path / "other"
    other.mkdir()
    foreign = store.submit(other, "elsewhere", 5.0)
    store.cancel(foreign.id)
    write_on(phone)
    assert post(phone, cookie, "more", reply_to=queued.id)[0] == 409
    assert post(phone, cookie, "more", reply_to=foreign.id)[0] == 409
    assert post(phone, cookie, "more", reply_to="nope")[0] == 400
    status, _, body = post(phone, cookie, "also the changelog", reply_to=done.id)
    assert status == 200
    task = re.search(r"task-[0-9a-f]{10}", json.loads(body)["message"]).group(0)
    assert f"Reply to the finished task {done.id}" in TaskStore().get(task).description


def test_each_request_is_printed_in_the_terminal(phone, project, cookie):
    write_on(phone)
    post(phone, cookie, "print me")
    assert any("request from phone" in line for line in phone.printed)


def test_a_request_that_cannot_be_queued_changes_nothing(phone, project, cookie, monkeypatch):
    write_on(phone)

    def broken(*args, **kwargs):
        raise OSError("disk")

    monkeypatch.setattr(chat_team, "submit_task", broken)
    assert post(phone, cookie, "hello")[0] == 500
    assert len(phone.writing._times) == 0
    assert queued_count(project) == 0


def test_the_terminal_switch_says_what_it_did(phone, project):
    echoed: List[str] = []
    terminal = PhoneTerminal(phone, echoed.append)
    terminal.handle("writing on")
    terminal.handle("writing off")
    assert any("Writing from the phone: on." in line for line in echoed)
    assert any("Writing from the phone: off." in line for line in echoed)


@pytest.mark.parametrize(
    "sentence",
    ["I want to write from my phone", "telefonumdan yazmak istiyorum", "telefondan yaz"],
)
def test_a_sentence_in_the_console_means_the_phone_page(sentence):
    from anka.cli import actions, plain_words
    from anka.cli.commands import COMMANDS

    assert plain_words.pick(sentence) == ("phone", "")
    assert actions.ACTIONS["phone"].command == "/phone"
    assert any(command.startswith("/phone") for command in COMMANDS)
