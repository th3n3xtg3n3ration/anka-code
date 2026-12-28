# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers from the phone (anka/screen/phone_answers.py): off by default, the owner's paired
phone only, the same limits as the chat answers, one answer per question, ten minutes."""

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

from anka.agent import hidden
from anka.cli import language
from anka.execution import away_answers
from anka.execution.parking import fingerprint
from anka.kernel.store import WAITING, TaskStore
from anka.screen.phone import COOKIE, PhoneServer, PhoneTerminal
from anka.screen.phone_answers import OFFER_SECONDS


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


# Off by default, and the owner's switch -------------------------------------------


def test_answers_are_off_by_default_and_nothing_is_offered(phone, project):
    wait_for(project, edit())
    cookie = pair(phone)
    data = listing(phone, cookie)
    assert data["on"] is False and data["items"] == []


def test_a_post_while_off_is_refused_even_with_a_right_digest(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    status, _, body = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 403
    assert "off" in json.loads(body)["message"].lower()
    assert answered_by(task).startswith(WAITING)


def test_the_terminal_switches_answers_on_and_off_and_says_so(phone, project):
    echoed: List[str] = []
    terminal = PhoneTerminal(phone, echoed.append)
    terminal.handle("answers on")
    assert phone.answers.on is True
    terminal.handle("answers off")
    assert phone.answers.on is False
    assert any("Answers from the phone: on." in line for line in echoed)
    assert any("Answers from the phone: off." in line for line in echoed)


def test_a_questions_list_is_not_created_by_looking(phone, config_home):
    cookie = pair(phone)
    turn_on(phone)
    assert listing(phone, cookie)["items"] == []
    assert not (config_home / "tasks.db").exists()


# What the page shows -----------------------------------------------------------


def test_an_edit_in_the_project_is_shown_whole_and_can_be_answered(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    data = listing(phone, cookie)
    assert data["on"] is True
    (item,) = data["items"]
    assert item["answerable"] is True and item["task"] == task
    assert item["fingerprint"] == fingerprint(edit())
    assert "it wants to change plan.md" in item["text"] and "+new" in item["text"]


def test_a_command_outside_the_plain_list_is_answered_at_the_computer(phone, project):
    wait_for(project, command("rm -rf build"), "clean up")
    cookie = pair(phone)
    turn_on(phone)
    (item,) = listing(phone, cookie)["items"]
    assert item["answerable"] is False
    assert item["fingerprint"] == ""
    assert item["note"] == "Answer it at the computer."


def test_a_company_rule_in_force_shows_answer_at_the_computer(phone, project, monkeypatch):
    wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: (["a layer"], []))
    (item,) = listing(phone, cookie)["items"]
    assert item["answerable"] is False and item["note"] == "Answer it at the computer."


def test_a_saved_secret_in_the_changed_lines_never_reaches_the_phone(phone, project, monkeypatch):
    monkeypatch.setattr(hidden, "known_values", lambda: ["SAVED-VALUE-7731"])
    wait_for(project, edit(changed="+token = SAVED-VALUE-7731"))
    cookie = pair(phone)
    turn_on(phone)
    (item,) = listing(phone, cookie)["items"]
    assert "SAVED-VALUE-7731" not in json.dumps(item)
    assert item["answerable"] is False and item["note"] == "Answer it at the computer."


def test_a_key_in_the_changed_lines_never_reaches_the_phone(phone, project):
    wait_for(project, edit(changed="+token = sk-ant-abcdefgh12345678"))
    cookie = pair(phone)
    turn_on(phone)
    (item,) = listing(phone, cookie)["items"]
    assert "sk-ant" not in json.dumps(item)
    assert item["answerable"] is False


def test_the_question_of_another_project_is_not_listed_or_answered(phone, project, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "plan.md").write_text("old\n", encoding="utf-8")
    foreign = wait_for(other, edit())
    cookie = pair(phone)
    turn_on(phone)
    assert listing(phone, cookie)["items"] == []
    status, _, _ = answer(phone, cookie, foreign, fingerprint(edit()))
    assert status == 409
    assert answered_by(foreign).startswith(WAITING)


# Answering ----------------------------------------------------------------------


def test_allow_once_queues_the_task_and_keeps_the_phone_as_origin(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)  # The page shows the question first: that makes the offer.
    status, _, body = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 200 and json.loads(body)["message"] == "Allowed once."
    assert answered_by(task) == "queued|phone"


def test_refuse_cancels_the_task_and_keeps_the_phone_as_origin(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)  # The page shows the question first: that makes the offer.
    status, _, body = answer(phone, cookie, task, fingerprint(edit()), verb="no")
    assert status == 200 and json.loads(body)["message"] == "Refused."
    assert answered_by(task).endswith("|phone")
    assert not answered_by(task).startswith(WAITING)


def test_a_guests_or_an_old_cookie_is_unpaired(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    phone.drop_device()
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 401
    assert answered_by(task).startswith(WAITING)


def test_no_cookie_at_all_is_refused(phone, project):
    task = wait_for(project, edit())
    pair(phone)
    turn_on(phone)
    status, _, _ = answer(phone, None, task, fingerprint(edit()))
    assert status == 401


def test_another_origin_or_a_missing_token_is_refused(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()), origin="http://evil.example")
    assert status == 403
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()), token="none")
    assert status == 403
    assert answered_by(task).startswith(WAITING)


def test_a_replayed_answer_counts_once(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)  # The page shows the question first: that makes the offer.
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 200
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()), verb="no")
    assert status == 409
    assert answered_by(task) == "queued|phone"


def test_a_changed_question_is_not_answered(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    other = fingerprint(edit(path="other.md"))
    status, _, _ = answer(phone, cookie, task, other)
    assert status == 409
    assert answered_by(task).startswith(WAITING)


def test_a_question_that_changed_after_the_offer_is_not_answered(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    db = sqlite3.connect(str(TaskStore().path))
    try:
        db.execute(
            "UPDATE tasks SET question = ? WHERE id = ?",
            (json.dumps(dict(edit(changed="+other"), text="plan.md other")), task),
        )
        db.commit()
    finally:
        db.close()
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 409
    assert answered_by(task).startswith(WAITING)


def test_an_answer_is_only_for_ten_minutes_after_the_offer(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    phone.answers.clock.now += OFFER_SECONDS + 1
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 409
    assert answered_by(task).startswith(WAITING)


def test_two_answers_at_once_let_in_only_one(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    results = []
    barrier = threading.Barrier(6)

    def go() -> None:
        barrier.wait()
        results.append(answer(phone, cookie, task, fingerprint(edit()))[0])

    threads = [threading.Thread(target=go) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert sorted(results) == [200] + [409] * 5
    assert answered_by(task) == "queued|phone"


def test_a_company_rule_that_comes_in_after_the_offer_stops_the_answer(phone, project, monkeypatch):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: (["a layer"], []))
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 409
    assert answered_by(task).startswith(WAITING)


def test_an_unknown_or_bad_body_is_refused_without_a_task_change(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)  # The page shows the question first: that makes the offer.
    assert call(phone, "POST", "/api/answer", cookie=cookie, body=b"not json")[0] == 400
    assert answer(phone, cookie, "task-0000000000", fingerprint(edit()))[0] == 409
    assert answer(phone, cookie, task, "x" * 64)[0] == 400
    assert answer(phone, cookie, task, "a" * 64)[0] == 409
    assert answer(phone, cookie, task, fingerprint(edit()), verb="maybe")[0] == 400
    assert answer(phone, cookie, ["list"], fingerprint(edit()))[0] == 400
    assert answered_by(task).startswith(WAITING)


# The tunnel -----------------------------------------------------------------------


def test_answers_stop_while_a_tunnel_runs_unless_the_owner_said_so(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    echoed: List[str] = []
    terminal = PhoneTerminal(phone, echoed.append)
    phone.tunnel_id = lambda: "tunnel-1"
    terminal.handle("answers on")
    assert phone.answers.on is False
    assert any("tunnel" in line.lower() for line in echoed)
    status, _, _ = answer(phone, cookie, task, fingerprint(edit()))
    assert status == 403
    terminal.handle("answers on tunnel")
    listing(phone, cookie)
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 200


def test_a_new_tunnel_needs_its_own_yes(phone, project):
    wait_for(project, edit())
    cookie = pair(phone)
    terminal = PhoneTerminal(phone, lambda line: None)
    phone.tunnel_id = lambda: "tunnel-1"
    terminal.handle("answers on tunnel")
    assert listing(phone, cookie)["on"] is True
    phone.tunnel_id = lambda: "tunnel-2"
    assert listing(phone, cookie)["on"] is False


# Every answer is printed ------------------------------------------------------------


def test_every_answer_is_printed_in_the_terminal_with_its_time(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)  # The page shows the question first: that makes the offer.
    answer(phone, cookie, task, fingerprint(edit()))
    assert any(task in line and "phone" in line for line in phone.printed)


def test_one_offer_reaches_the_store_once_even_if_the_task_still_waits(phone, project, monkeypatch):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    calls = []
    monkeypatch.setattr(TaskStore, "answer", lambda self, *a, **k: calls.append(a))
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 200
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 409
    assert len(calls) == 1


def test_a_tunnel_that_starts_after_the_offer_stops_the_answer(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    phone.tunnel_id = lambda: "tunnel-9"
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 403
    assert answered_by(task).startswith(WAITING)


def test_an_offer_for_another_project_is_never_answered(phone, tmp_path, project):
    other = tmp_path / "other"
    other.mkdir()
    (other / "plan.md").write_text("old\n", encoding="utf-8")
    foreign = wait_for(other, edit())
    cookie = pair(phone)
    turn_on(phone)
    # A forged offer for a task of another project: the arrival check still refuses it.
    from anka.screen.phone_answers import _Offer

    phone.answers._offers[(foreign, fingerprint(edit()))] = _Offer(phone.answers.clock())
    assert answer(phone, cookie, foreign, fingerprint(edit()))[0] == 409
    assert answered_by(foreign).startswith(WAITING)


def test_an_offer_older_than_ten_minutes_is_shown_at_the_computer(phone, project):
    wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    assert listing(phone, cookie)["items"][0]["answerable"] is True
    phone.answers.clock.now += OFFER_SECONDS + 1
    (item,) = listing(phone, cookie)["items"]
    assert item["answerable"] is False and item["note"] == "Answer it at the computer."


def test_a_change_too_long_to_show_is_not_answered_even_with_the_same_fingerprint(phone, project):
    task = wait_for(project, edit())
    cookie = pair(phone)
    turn_on(phone)
    listing(phone, cookie)
    db = sqlite3.connect(str(TaskStore().path))
    try:
        long_question = dict(edit(), changed="+ line\n" * 41, changed_count=41)
        db.execute("UPDATE tasks SET question = ? WHERE id = ?", (json.dumps(long_question), task))
        db.commit()
    finally:
        db.close()
    assert fingerprint(edit()) == fingerprint(TaskStore().get(task).question)
    assert answer(phone, cookie, task, fingerprint(edit()))[0] == 409
    assert answered_by(task).startswith(WAITING)


def test_the_yes_for_a_tunnel_ends_with_that_tunnel(phone):
    from anka.screen import tunnel

    del phone.tunnel_id  # The server's own, not the stand-in of the fixture.
    phone.tunnel = tunnel.Running(None, None)
    assert phone.answers.switch("on") == "answers_tunnel_refused"
    assert phone.answers.switch("on tunnel") == "answers_on_tunnel"
    assert phone.answers.listing()["on"] is True
    phone.tunnel = tunnel.Running(None, None)
    assert phone.answers.listing() == {"on": False, "reason": "answers_off", "items": []}
    phone.tunnel = None
    assert phone.answers.on is False and phone.answers.switch("on") == "answers_on"
    phone.tunnel = tunnel.Running(None, None)
    assert phone.answers.listing()["reason"] == "answers_tunnel_blocked"
