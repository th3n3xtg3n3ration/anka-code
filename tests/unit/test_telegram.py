# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for `anka telegram`: a fake Telegram server on loopback, pairing, answers and news."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

import pytest
from typer.testing import CliRunner

from anka.cli import chat_news as chat_news_module
from anka.cli import language, telegram
from anka.cli.credentials import CredentialManager
from anka.cli.main import app
from anka.cli.telegram import (
    Bot,
    Desk,
    News,
    TelegramError,
    command_of,
    load_state,
    read_incoming,
    run_bot,
    run_setup,
    save_state,
    state_path,
    turn_off,
)
from anka.kernel.store import CANCELLED, QUEUED, TaskStore
from anka.workspace import config_root

TOKEN = "1234567:TESTTOKEN_abcdefghijklmnopqrstuvwxyz"
OWNER = 424242
STRANGER = 777
BOT = "anka_test_bot"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    """Every test has its own Anka folder; the user's keys and environment are never read."""
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.delenv("TELEGRAM_API_KEY", raising=False)
    yield folder
    language.use("en")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Fake(ThreadingHTTPServer):
    """A Telegram Bot API stand-in on loopback. Updates come per getUpdates call, by call number."""

    def __init__(self, token: str = TOKEN) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.token = token
        self.lock = threading.Lock()
        self.reset()
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    def reset(self) -> None:
        self.pending: List[Dict[str, Any]] = []
        self.scheduled: Dict[int, Any] = {}  # getUpdates call number -> updates, or a function
        self.get_updates_calls = 0
        self.sent: List[Dict[str, Any]] = []
        self.paths: List[str] = []
        self.answers: Dict[str, List[Any]] = {}  # method -> answers given first, in order
        self.me = {"id": 1, "is_bot": True, "username": BOT}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def factory(self, token: str) -> Bot:
        return Bot(token, base=self.url, local_test=True)

    def close(self) -> None:
        self.shutdown()
        self.server_close()

    def sent_texts(self) -> List[str]:
        return [item["text"] for item in self.sent]


class _Handler(BaseHTTPRequestHandler):
    server: Fake

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _reply(self, status: int, body: Dict[str, Any], headers: Dict[str, str] = None) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        fake = self.server
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        with fake.lock:
            fake.paths.append(self.path)
            prefix = f"/bot{fake.token}/"
            if not self.path.startswith(prefix):
                return self._reply(404, {"ok": False, "description": "Not Found"})
            method = self.path[len(prefix) :]
            queued = fake.answers.get(method)
            if queued:
                status, answer, headers = queued.pop(0)
                return self._reply(status, answer, headers)
            if method == "redirected":
                return self._reply(302, {}, {"Location": "/elsewhere"})
            if method == "getMe":
                return self._reply(200, {"ok": True, "result": fake.me})
            if method == "getUpdates":
                return self._updates(fake, body)
            if method == "sendMessage":
                fake.sent.append(body)
                return self._reply(200, {"ok": True, "result": {"message_id": 1}})
            return self._reply(404, {"ok": False, "description": "Not Found"})

    def _updates(self, fake: Fake, body: Dict[str, Any]) -> None:
        fake.get_updates_calls += 1
        scheduled = fake.scheduled.pop(fake.get_updates_calls, None)
        if callable(scheduled):
            scheduled = scheduled()
        offset = int(body.get("offset") or 0)
        fake.pending = [item for item in fake.pending if item["update_id"] >= offset]
        self._reply(200, {"ok": True, "result": list(scheduled or []) + list(fake.pending)})
        fake.pending = []  # Sent once; a real server keeps it until the offset passes it.


@pytest.fixture
def fake():
    server = Fake()
    yield server
    server.close()


def message(update_id: int, text: str, user: int = OWNER, kind: str = "private", **extra: Any):
    chat = {"id": user, "type": "private"} if kind == "private" else {"id": -100, "type": kind}
    body: Dict[str, Any] = {
        "message_id": update_id,
        "date": 1,
        "chat": chat,
        "from": {"id": user, "is_bot": False, "first_name": "Ana"},
        "text": text,
    }
    body.update(extra)
    return {"update_id": update_id, "message": body}


def code_in(lines: List[str]) -> str:
    """The newest code the terminal showed."""
    codes = [re.search(r"Send this code to your bot: (\S+)", line) for line in lines]
    return [match.group(1) for match in codes if match][-1]


def setup(
    fake: Fake,
    echoed: List[str],
    confirm=lambda question: True,
    calls: int = 4,
    waits: List[float] = None,
) -> int:
    return run_setup(
        echoed.append,
        lambda: TOKEN,
        confirm,
        fake.factory,
        clock=Clock(),
        should_stop=lambda: fake.get_updates_calls >= calls,
        sleep=(waits if waits is not None else []).append,
    )


def paired(fake: Fake) -> None:
    """The owner is paired as after a real setup; the fake forgets the setup's traffic."""
    echoed: List[str] = []
    fake.scheduled[2] = lambda: [message(10, code_in(echoed))]
    assert setup(fake, echoed, calls=3) == 0
    assert "Paired. Anka answers only this number." in echoed
    fake.reset()


def run(fake: Fake, workspace: Path, calls: int, echoed: List[str] = None) -> int:
    lines = echoed if echoed is not None else []
    return run_bot(
        workspace,
        lines.append,
        fake.factory,
        clock=Clock(),
        sleep=lambda seconds: None,
        should_stop=lambda: fake.get_updates_calls >= calls,
    )


# Setup and the pairing ----------------------------------------------------------


def test_a_stranger_gets_no_answer_before_the_owner_is_paired(fake):
    echoed: List[str] = []
    fake.scheduled[2] = lambda: [
        message(5, "status", user=STRANGER),
        message(6, "status"),  # The owner, before the code: a wrong try, and silence.
        message(7, "/status", user=STRANGER),
    ]
    fake.scheduled[3] = lambda: [message(9, code_in(echoed))]
    assert setup(fake, echoed, calls=4) == 0
    assert fake.sent_texts() == ["Connected. Send help to see what you can ask."]
    assert fake.sent[0]["chat_id"] == OWNER
    assert load_state(state_path()).user_id == OWNER


def test_the_stranger_with_the_right_code_is_refused_when_the_terminal_says_no(fake):
    echoed: List[str] = []
    fake.scheduled[2] = lambda: [message(10, code_in(echoed), user=STRANGER)]
    assert setup(fake, echoed, confirm=lambda question: False, calls=3) == 1
    assert any(line.startswith("Refused. A new code:") for line in echoed)
    assert fake.sent == []
    assert load_state(state_path()).user_id == 0


def test_a_used_code_is_closed_for_everybody(fake):
    echoed: List[str] = []
    used: Dict[str, str] = {}

    def first():
        used["code"] = code_in(echoed)
        return [message(10, used["code"])]

    fake.scheduled[2] = first
    fake.scheduled[3] = lambda: [message(11, used["code"], user=STRANGER)]
    assert setup(fake, echoed, confirm=lambda question: False, calls=4) == 1
    assert fake.sent == []  # The code was used by the owner once, so the stranger gets nothing.
    assert load_state(state_path()).user_id == 0


def test_five_wrong_codes_end_the_code_and_a_new_one_is_shown(fake):
    echoed: List[str] = []
    old: Dict[str, str] = {}

    def five_wrong():
        old["code"] = code_in(echoed)
        return [message(20 + n, "nope", user=STRANGER) for n in range(5)]

    fake.scheduled[2] = five_wrong
    fake.scheduled[3] = lambda: [message(30, old["code"])]
    assert setup(fake, echoed, calls=4) == 1
    assert any("The code is no longer valid" in line for line in echoed)
    assert fake.sent == []
    assert load_state(state_path()).user_id == 0


def test_a_token_telegram_does_not_accept_is_refused_and_not_saved(fake):
    fake.answers["getMe"] = [(401, {"ok": False, "description": "Unauthorized"}, {})]
    echoed: List[str] = []
    assert setup(fake, echoed, calls=1) == 1
    assert echoed[-1] == "Telegram does not accept this token"
    assert CredentialManager().get_key(telegram.SERVICE) is None


def test_text_that_is_not_a_token_is_refused_before_any_call(fake):
    echoed: List[str] = []
    code = run_setup(echoed.append, lambda: "not a token", lambda q: True, fake.factory)
    assert code == 1
    assert fake.paths == []
    assert echoed[-1] == "This is not a token from BotFather. Nothing was saved."


def test_the_token_is_stored_only_by_the_credential_manager(fake, home):
    echoed: List[str] = []
    fake.scheduled[2] = lambda: [message(10, code_in(echoed))]
    assert setup(fake, echoed, calls=3) == 0
    assert CredentialManager().get_key(telegram.SERVICE) == TOKEN
    for path in home.rglob("*"):
        if path.is_file() and path.name != "credentials.json":
            assert TOKEN not in path.read_text(encoding="utf-8", errors="replace"), path
    assert TOKEN not in "\n".join(echoed)


def test_the_state_file_holds_only_the_number_and_the_last_update(fake):
    paired(fake)
    body = json.loads(state_path().read_text(encoding="utf-8"))
    assert set(body) == {"user_id", "last_update", "steps"}
    assert body["user_id"] == OWNER
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(state_path()).st_mode) == 0o600


# The bot's own rules --------------------------------------------------------------


def test_the_address_is_fixed_and_a_test_address_needs_the_test_flag():
    with pytest.raises(ValueError):
        Bot(TOKEN, base="http://127.0.0.1:9")
    with pytest.raises(ValueError):
        Bot(TOKEN, base="https://example.com", local_test=True)
    Bot(TOKEN)


def test_a_redirect_is_not_followed(fake):
    with pytest.raises(TelegramError):
        fake.factory(TOKEN)._call("redirected", {}, 5)
    assert not any(path.endswith("/elsewhere") for path in fake.paths)


def test_errors_never_carry_the_token_or_the_url(home):
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    echoed: List[str] = []
    bot = Bot(TOKEN, base=f"http://127.0.0.1:{port}", local_test=True)
    with pytest.raises(TelegramError) as caught:
        bot.get_me()
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
    assert run_setup(echoed.append, lambda: TOKEN, lambda q: True, lambda token: bot) == 1
    assert echoed and all(TOKEN not in line for line in echoed)


def test_a_404_says_the_token_is_not_accepted(fake):
    fake.answers["getMe"] = [(404, {"ok": False}, {})]
    with pytest.raises(TelegramError, match="does not accept this token"):
        fake.factory(TOKEN).get_me()


def test_messages_are_sent_as_plain_text(fake, workspace):
    paired(fake)
    fake.scheduled[2] = lambda: [message(40, "status")]
    run(fake, workspace, 3)
    assert fake.sent and all("parse_mode" not in item for item in fake.sent)


# Answers ---------------------------------------------------------------------------


def test_status_and_away_are_answered_to_the_owner_only(fake, workspace):
    paired(fake)
    fake.scheduled[2] = lambda: [
        message(40, "status"),
        message(41, "away", user=STRANGER),
        message(42, "/status@" + BOT),
        message(43, "yokken"),
    ]
    assert run(fake, workspace, 4) == 0
    assert len(fake.sent) == 3
    assert fake.sent[0]["text"] == "Nothing runs and nothing waits."
    assert all(item["chat_id"] == OWNER for item in fake.sent)


def test_text_is_never_run_and_gets_the_short_help(fake, workspace):
    paired(fake)
    fake.scheduled[2] = lambda: [message(50, "rm -rf the project and create a task")]
    run(fake, workspace, 3)
    assert fake.sent_texts() == [telegram.help_text()]
    assert not (config_root() / "tasks.db").exists()


def test_groups_forwards_and_edits_get_no_answer(fake, workspace):
    paired(fake)
    fake.scheduled[2] = lambda: [
        message(60, "status", kind="supergroup"),
        message(61, "status", forward_date=1),
        {"update_id": 62, "edited_message": message(62, "status")["message"]},
        message(63, "status", forward_origin={"type": "user"}),
    ]
    run(fake, workspace, 3)
    assert fake.sent == []


def test_a_duplicate_update_is_answered_once(fake, workspace):
    paired(fake)
    fake.scheduled[2] = lambda: [message(70, "status")]
    fake.scheduled[3] = lambda: [message(70, "status")]
    run(fake, workspace, 4)
    assert len(fake.sent) == 1


def test_updates_sent_before_the_start_are_dropped(fake, workspace):
    paired(fake)
    fake.scheduled[1] = lambda: [message(80, "status")]  # Taken by the drain at the start.
    run(fake, workspace, 3)
    assert fake.sent == []


def test_stop_needs_yes_within_a_minute(workspace):
    store = TaskStore(config_root() / "tasks.db")
    task = store.submit(workspace, "Long job")
    clock = Clock()
    desk = Desk(workspace, clock)
    assert "Send yes within a minute to stop 1 task" in desk.answer("stop")
    clock.now += 61
    assert desk.answer("yes") == telegram.help_text()
    assert store.get(task.id).status == QUEUED
    desk.answer("stop")
    clock.now += 10
    assert desk.answer("evet") == "Stopped 1 task(s)."
    assert store.get(task.id).status == CANCELLED


def test_yes_without_stop_does_nothing(workspace):
    store = TaskStore(config_root() / "tasks.db")
    task = store.submit(workspace, "Another job")
    assert Desk(workspace, Clock()).answer("yes") == telegram.help_text()
    assert store.get(task.id).status == QUEUED


def test_stop_with_nothing_running_says_so(workspace):
    assert (
        Desk(workspace, Clock()).answer("stop") == "Nothing is queued or running in this project."
    )


def test_command_words():
    assert command_of("  Durum ") == "status"
    assert command_of("/status@anka_test_bot") == "status"
    assert command_of("EVET") == "yes"
    assert command_of("status now") == ""
    assert command_of("rm -rf /") == ""


def test_paths_are_not_sent():
    assert telegram._no_paths("changed: src/app.py and /etc/hosts") == (
        "changed: a path and a path"
    )


# News -----------------------------------------------------------------------------


def test_news_is_one_grouped_message_at_most_every_five_seconds(workspace):
    store = TaskStore(config_root() / "tasks.db")
    clock = Clock()
    news = News(workspace, clock)
    assert news.tick() is None  # The start: what is finished already is not news.
    first = store.submit(workspace, "Fix the parser")
    second = store.submit(workspace, "Add a test")
    store.claim_next(workspace, owner="w-1-x")
    store.finish(first.id, "w-1-x", "succeeded", None, {"validation": "passed"})
    store.claim_next(workspace, owner="w-2-x")
    store.finish(second.id, "w-2-x", "failed", "boom", {"validation": "failed"})
    text = news.tick()
    assert text is not None
    assert "Finished: Fix the parser. tests passed." in text
    assert "Failed: Add a test." in text
    assert news.tick() is None  # Nothing new.
    third = store.submit(workspace, "Later job")
    store.claim_next(workspace, owner="w-3-x")
    store.finish(third.id, "w-3-x", "succeeded", None, {})
    clock.now += 2
    assert news.tick() is None  # Within five seconds of the last message: held, not sent.
    clock.now += 5
    assert news.tick() == "Finished: Later job. no test ran."


def test_a_stopped_task_is_news_and_a_held_message_is_kept(workspace):
    store = TaskStore(config_root() / "tasks.db")
    clock = Clock()
    news = News(workspace, clock)
    news.tick()
    task = store.submit(workspace, "Repeat me")
    store.cancel(task.id)
    assert news.tick() == "Stopped: Repeat me."
    news.hold("Failed: Other.")
    clock.now += 6
    assert news.tick() == "Failed: Other."


def _plan_payload(*steps):
    """A look at the work: no finished tasks, and one run whose plan has these (step, status) pairs."""
    plan = [{"step": text, "status": status} for text, status in steps]
    runs = [{"title": "Fix the parser", "plan": plan, "waiting": None}] if steps else []
    return {"queue": {"columns": {"done": [], "failed": []}}, "runs": runs}


def test_each_step_is_told_when_it_starts_and_when_it_is_done(workspace, monkeypatch):

    looks = [
        _plan_payload(("Read the parser", "in_progress")),  # The start: nothing is news yet.
        _plan_payload(("Read the parser", "in_progress"), ("Fix the bug", "pending")),
        _plan_payload(("Read the parser", "done"), ("Fix the bug", "in_progress")),
        _plan_payload(("Read the parser", "done"), ("Fix the bug", "done")),
    ]
    monkeypatch.setattr(chat_news_module, "look_payload", lambda *args: looks.pop(0))
    clock = Clock()
    news = News(workspace, clock, steps=lambda: True)
    assert news.tick() is None
    assert news.tick() is None  # Pending is not news; the step is not started yet.
    text = news.tick()
    assert text == "Step done: Read the parser\nStep started: Fix the bug"
    clock.now += 6
    assert news.tick() == "Step done: Fix the bug"


def test_a_step_that_was_already_done_at_the_start_is_not_news(workspace, monkeypatch):

    looks = [_plan_payload(("Old step", "done")), _plan_payload(("Old step", "done"))]
    monkeypatch.setattr(chat_news_module, "look_payload", lambda *args: looks.pop(0))
    news = News(workspace, Clock(), steps=lambda: True)
    news.tick()
    assert news.tick() is None


def test_a_step_that_is_still_running_is_told_once(workspace, monkeypatch):

    running = _plan_payload(("Run the tests", "in_progress"))
    looks = [_plan_payload(), running, running, running]
    monkeypatch.setattr(chat_news_module, "look_payload", lambda *args: looks.pop(0))
    clock = Clock()
    news = News(workspace, clock, steps=lambda: True)
    news.tick()
    assert news.tick() == "Step started: Run the tests"
    clock.now += 6
    assert news.tick() is None
    clock.now += 6
    assert news.tick() is None


def test_news_reaches_the_owner_while_the_bot_runs(fake, workspace):
    paired(fake)
    store = TaskStore(config_root() / "tasks.db")

    def finish_after_the_start():
        task = store.submit(workspace, "Finish me")
        store.claim_next(workspace, owner="x-1-x")
        store.finish(task.id, "x-1-x", "succeeded", None, {"validation": "passed"})
        return []

    fake.scheduled[2] = finish_after_the_start
    run(fake, workspace, 4)
    assert "Finished: Finish me. tests passed." in fake.sent_texts()


# Running, errors and the rest --------------------------------------------------------


def test_run_refuses_without_setup(fake, workspace):
    echoed: List[str] = []
    assert run(fake, workspace, 1, echoed) == 1
    assert echoed == ["Telegram is not set up. Run: anka telegram setup"]


def test_the_terminal_starts_with_the_one_line_about_telegram(fake, workspace):
    paired(fake)
    echoed: List[str] = []
    run(fake, workspace, 2, echoed)
    assert echoed[0] == "Telegram itself can read these messages. Anka answers only @anka_test_bot."


def test_too_many_requests_wait_as_told_even_at_the_start(fake, workspace):
    paired(fake)
    fake.answers["getUpdates"] = [(429, {"ok": False, "parameters": {"retry_after": 7}}, {})]
    waits: List[float] = []
    run_bot(
        workspace,
        lambda line: None,
        fake.factory,
        clock=Clock(),
        sleep=waits.append,
        should_stop=lambda: fake.get_updates_calls >= 2,
    )
    assert waits[0] == 7.0


def test_failures_back_off_to_a_minute_and_are_said_once(fake, workspace):
    paired(fake)
    fake.answers["getUpdates"] = [(200, {"ok": True, "result": []}, {})] + [
        (500, {"ok": False}, {}) for _ in range(9)
    ]
    waits: List[float] = []
    echoed: List[str] = []
    run_bot(
        workspace,
        echoed.append,
        fake.factory,
        clock=Clock(),
        sleep=waits.append,
        should_stop=lambda: len(waits) >= 8,
    )
    assert waits == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0, 60.0]
    assert echoed.count("Telegram refused the request (500)") == 1


def test_a_conflict_is_said_once(fake, workspace):
    paired(fake)
    fake.answers["getUpdates"] = [(200, {"ok": True, "result": []}, {})] + [
        (409, {"ok": False}, {}) for _ in range(3)
    ]
    waits: List[float] = []
    echoed: List[str] = []
    run_bot(
        workspace,
        echoed.append,
        fake.factory,
        clock=Clock(),
        sleep=waits.append,
        should_stop=lambda: len(waits) >= 3,
    )
    assert sum("Another program asks Telegram" in line for line in echoed) == 1


def test_off_deletes_the_token_and_the_pairing(fake):
    paired(fake)
    assert turn_off(lambda line: None) == 0
    assert CredentialManager().get_key(telegram.SERVICE) is None
    assert not state_path().exists()


def test_the_command_runs_off_and_refuses_bad_words(home):
    runner = CliRunner()
    result = runner.invoke(app, ["telegram", "off"])
    assert result.exit_code == 0
    assert "Telegram is off" in result.output
    assert runner.invoke(app, ["telegram", "nonsense"]).exit_code == 2
    result = runner.invoke(app, ["telegram"])
    assert result.exit_code == 1
    assert "anka telegram setup" in result.output


def test_turkish_has_the_new_texts():
    assert language.TURKISH["Telegram is off: the token and the pairing are deleted."]
    assert language.TURKISH["Stopped {count} task(s)."]


def test_read_incoming_rejects_other_chats_and_bad_shapes():
    assert read_incoming({"update_id": 1}) is None
    assert read_incoming(message(1, "x", kind="channel")) is None
    assert read_incoming({"update_id": "x", "message": {"chat": {}, "from": {}}}) is None
    found = read_incoming(message(2, "status"))
    assert found is not None and found.user_id == OWNER and found.text == "status"


def test_a_malformed_token_cannot_leak_through_the_url_error(fake):
    broken = "1234567:TESTTOKEN\nabcdefghijklmnopqrstuvwxyz"
    with pytest.raises(TelegramError) as caught:
        Bot(broken, base=fake.url, local_test=True).get_me()
    assert "TESTTOKEN" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_a_429_without_a_usable_wait_waits_five_seconds(fake):
    fake.answers["getMe"] = [(429, {"ok": False, "parameters": ["odd"]}, {})]
    with pytest.raises(telegram.Refused) as caught:
        fake.factory(TOKEN).get_me()
    assert caught.value.retry_after == 5.0


def test_setup_waits_when_telegram_asks_and_then_pairs(fake):
    echoed: List[str] = []
    waits: List[float] = []
    fake.answers["getUpdates"] = [(429, {"ok": False, "parameters": {"retry_after": 3}}, {})]
    fake.scheduled[2] = lambda: [message(10, code_in(echoed))]  # call 1 is the start's retry
    assert setup(fake, echoed, calls=3, waits=waits) == 0
    assert waits == [3.0]
    assert "Paired. Anka answers only this number." in echoed


def test_setup_asks_again_after_a_dropped_connection(fake):
    echoed: List[str] = []
    waits: List[float] = []
    fake.answers["getUpdates"] = [
        (200, {"ok": True, "result": []}, {}),  # the start: nothing old
        (500, {"ok": False}, {}),  # then the connection fails once
    ]
    fake.scheduled[1] = lambda: [message(10, code_in(echoed))]
    assert setup(fake, echoed, calls=2, waits=waits) == 0
    assert waits == [telegram.SETUP_RETRY_SECONDS]
    assert echoed.count("Telegram refused the request (500)") == 1


# Groups: only a named member, only when mentioned, only the read words; the rest is held ----------

MEMBER = 777001


def mention() -> Dict[str, Any]:
    return {"entities": [{"type": "mention", "offset": 0, "length": len(BOT) + 1}]}


def team_members(members: List[str]) -> None:
    from anka.cli import chat_team

    chat_team.save_state(
        "telegram", {"owner": str(OWNER), "members": members, "dm": str(OWNER), "approvals": False}
    )


def test_a_member_mentioning_the_bot_gets_the_read_words_in_the_group(fake, workspace):
    paired(fake)
    team_members([str(MEMBER)])
    body = message(70, f"@{BOT} status", user=MEMBER, kind="supergroup", **mention())
    fake.scheduled[2] = lambda: [body]
    run(fake, workspace, 3)
    assert fake.sent and fake.sent[0]["chat_id"] == -100


def test_a_member_without_a_mention_is_not_heard_in_a_group(fake, workspace):
    from anka.cli.chat_rules import Held, held_path

    paired(fake)
    team_members([str(MEMBER)])
    fake.scheduled[2] = lambda: [
        message(71, "make a plan for the parser", user=MEMBER, kind="supergroup")
    ]
    run(fake, workspace, 3)
    assert fake.sent == []
    assert Held(held_path()).items() == []


def test_a_member_mentioning_the_bot_with_a_task_is_held_for_the_owner(fake, workspace):
    from anka.cli.chat_rules import Held, held_path

    paired(fake)
    team_members([str(MEMBER)])
    body = message(
        72, f"@{BOT} make a plan for the parser", user=MEMBER, kind="supergroup", **mention()
    )
    fake.scheduled[2] = lambda: [body]
    run(fake, workspace, 3)
    assert len(Held(held_path()).items()) == 1
    assert fake.sent and fake.sent[0]["chat_id"] == -100


def test_a_stranger_in_a_group_gets_nothing_even_when_mentioned(fake, workspace):
    paired(fake)
    team_members([str(MEMBER)])
    body = message(73, f"@{BOT} status", user=OWNER + 5, kind="supergroup", **mention())
    fake.scheduled[2] = lambda: [body]
    run(fake, workspace, 3)
    assert fake.sent == []


def test_steps_are_not_told_until_the_owner_says_yes(workspace, monkeypatch):

    looks = [
        _plan_payload(("Read the parser", "in_progress")),
        _plan_payload(("Read the parser", "done")),
    ]
    monkeypatch.setattr(chat_news_module, "look_payload", lambda *args: looks.pop(0))
    clock = Clock()
    news = News(workspace, clock)  # The default: the switch is off.
    news.tick()
    clock.now += 6
    assert news.tick() is None


def test_tell_me_each_step_asks_first_and_a_yes_turns_it_on(workspace):
    state = {"on": False}
    clock = Clock()
    desk = Desk(
        workspace,
        clock,
        steps=lambda: state["on"],
        set_steps=lambda on: state.update(on=on),
    )
    question = desk.answer("tell me each step")
    assert "yes within a minute" in question
    assert state["on"] is False  # Asking changes nothing.
    assert desk.answer("yes").startswith("Yes.")
    assert state["on"] is True
    assert desk.answer("tell me each step") == "Anka already tells you each step."


def test_anything_but_yes_keeps_steps_off(workspace):
    state = {"on": False}
    clock = Clock()
    desk = Desk(
        workspace, clock, steps=lambda: state["on"], set_steps=lambda on: state.update(on=on)
    )
    desk.answer("tell me each step")
    desk.answer("status")  # Another word cancels the question.
    assert desk.answer("yes") == telegram.help_text()  # Nothing to say yes to: no stop, no steps.
    assert state["on"] is False


def test_the_yes_for_steps_expires_after_a_minute(workspace):
    state = {"on": False}
    clock = Clock()
    desk = Desk(
        workspace, clock, steps=lambda: state["on"], set_steps=lambda on: state.update(on=on)
    )
    desk.answer("tell me each step")
    clock.now += 61
    desk.answer("yes")
    assert state["on"] is False


def test_stop_telling_steps_turns_them_off_at_once(workspace):
    state = {"on": True}
    desk = Desk(
        workspace, Clock(), steps=lambda: state["on"], set_steps=lambda on: state.update(on=on)
    )
    assert desk.answer("stop telling steps") == "Anka no longer tells you each step."
    assert state["on"] is False


def test_the_state_keeps_the_step_switch_across_starts(home):
    path = state_path()
    save_state(path, telegram.State(42, 7, True))
    assert load_state(path).steps is True
    save_state(path, telegram.State(42, 7, False))
    assert load_state(path).steps is False


# The owner's private chat: approvals and files, through the shared rules --------------------------


def photo(update_id: int, user: int = OWNER, size: int = 20, caption: str = "") -> Dict[str, Any]:
    body = message(update_id, caption, user=user)["message"]
    del body["text"]
    body["photo"] = [{"file_id": "F1", "file_size": size}]
    if caption:
        body["caption"] = caption
    return {"update_id": update_id, "message": body}


def test_the_owner_approves_a_held_proposal_in_private(fake, workspace, home):
    from anka.cli.chat_rules import Held, held_path
    from anka.kernel.store import TaskStore

    paired(fake)
    team_members([])
    number = Held(held_path()).add("slack", str(workspace), "Ben U1", "make a plan for the parser")
    fake.scheduled[2] = lambda: [message(80, f"approve {number}")]
    run(fake, workspace, 3)
    assert fake.sent and "Started" in fake.sent[-1]["text"]
    assert len(TaskStore().list(workspace)) == 1


def test_a_photo_from_the_owner_is_fetched_saved_and_named_in_the_task(
    fake, workspace, home, monkeypatch
):
    from anka.cli import telegram as telegram_module
    from anka.kernel.store import TaskStore

    seen = []

    def fetch(self, file_id, size):
        seen.append((file_id, size))
        return b"\xff\xd8\xff\xe0" + b"0" * 20

    monkeypatch.setattr(telegram_module.Bot, "fetch_file", fetch)
    paired(fake)
    team_members([])
    fake.scheduled[2] = lambda: [photo(81, caption="describe this")]
    run(fake, workspace, 3)
    assert seen == [("F1", 20)]
    assert fake.sent and fake.sent[-1]["text"].startswith("Started")
    assert "chat/inbox/telegram" in TaskStore().list(workspace)[-1].description.replace("\\", "/")


def test_a_photo_over_20_mb_is_refused_and_not_fetched(fake, workspace, home, monkeypatch):
    from anka.cli import telegram as telegram_module

    seen = []
    monkeypatch.setattr(
        telegram_module.Bot, "fetch_file", lambda self, file_id, size: seen.append(size) or b""
    )
    paired(fake)
    team_members([])
    fake.scheduled[2] = lambda: [photo(82, size=21 * 1024 * 1024, caption="look")]
    run(fake, workspace, 3)
    assert seen == []  # The size as Telegram sent it is refused before any download.
    assert fake.sent and "20 MB" in fake.sent[-1]["text"]


def test_the_token_is_never_in_a_file_error(home):
    from anka.cli.telegram import Bot, TelegramError

    bot = Bot(TOKEN)

    class Broken:
        def open(self, request, timeout=None):
            raise OSError(f"could not reach {request.full_url}")

    bot._opener = Broken()
    bot._call = lambda method, params, seconds: {"file_path": "photos/p1.jpg"}
    try:
        bot.fetch_file("F1", 10)
    except TelegramError as exc:
        assert TOKEN not in str(exc) and "api.telegram.org" not in str(exc)
        return
    raise AssertionError("the download should have failed")


def document(
    update_id: int, user: int, name: str, data_size: int, caption: str, kind: str = "supergroup"
):
    body = message(update_id, caption, user=user, kind=kind)["message"]
    body["document"] = {"file_id": "F9", "file_name": name, "file_size": data_size}
    body["entities"] = [{"type": "mention", "offset": 0, "length": len(BOT) + 1}]
    body["text"] = caption
    return {"update_id": update_id, "message": body}


def test_a_members_file_in_a_group_is_held_and_fetched_only_on_the_owners_yes(
    fake, workspace, home, monkeypatch
):
    from anka.cli import telegram as telegram_module
    from anka.cli.chat_rules import Held, held_path

    seen = []

    def fetch(self, file_id, size):
        seen.append((file_id, size))
        return b"%PDF-1.4 " + b"0" * 40

    monkeypatch.setattr(telegram_module.Bot, "fetch_file", fetch)
    paired(fake)
    team_members([str(MEMBER)])
    fake.scheduled[2] = lambda: [document(90, MEMBER, "plan.pdf", 50, f"@{BOT} please check this")]
    run(fake, workspace, 3)
    assert seen == []  # Held: nothing is downloaded from a member before the owner's yes.
    held = Held(held_path()).items()
    assert len(held) == 1 and held[0]["attachments"][0]["name"] == "plan.pdf"
    fake.reset()
    fake.scheduled[2] = lambda: [message(91, "approve 1")]
    run(fake, workspace, 3)
    assert seen == [("F9", 50)]  # The yes fetches the file, and the task starts with it.
    assert Held(held_path()).items() == []
    assert fake.sent and fake.sent[-1]["text"].startswith("Started")


def test_a_members_file_without_a_mention_in_a_group_is_not_read(
    fake, workspace, home, monkeypatch
):
    from anka.cli import telegram as telegram_module
    from anka.cli.chat_rules import Held, held_path

    monkeypatch.setattr(telegram_module.Bot, "fetch_file", lambda self, file_id, size: b"")
    paired(fake)
    team_members([str(MEMBER)])
    body = document(92, MEMBER, "plan.pdf", 50, "please check this")
    body["message"]["entities"] = []
    fake.scheduled[2] = lambda: [body]
    run(fake, workspace, 3)
    assert Held(held_path()).items() == []
    assert fake.sent == []
