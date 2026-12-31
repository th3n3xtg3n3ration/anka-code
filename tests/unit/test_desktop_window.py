# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's own life: closing with work running, hiding, coming back, updating, restarting.

No window is opened: pywebview is replaced by a small fake, and the asks of `anka desktop` go
over the real loopback socket of this machine.
"""

import subprocess
import sys
import time
import types

import pytest

from anka.cli import update
from anka.desktop import api as api_module
from anka.desktop import single
from anka.desktop.api import Api
from anka.desktop.single import Keeper, ask_shown, lock_path


class FakeWindow:
    def __init__(self):
        self.calls = []

    def hide(self):
        self.calls.append("hide")

    def show(self):
        self.calls.append("show")

    def destroy(self):
        self.calls.append("destroy")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    window = FakeWindow()
    instance = Api(folder=None)
    instance._window = window
    instance.window_calls = window.calls
    return instance


def with_work(api, tmp_path):
    """One open project with a conversation that is still working."""
    project = api._open(tmp_path)
    project.conversations["c1"] = {"id": "c1", "state": "working"}
    return project


def test_closing_without_work_lets_the_window_close(api):
    assert api.on_closing() is True
    assert api.window_calls == []


def test_closing_with_work_asks_the_page(api, tmp_path, monkeypatch):
    with_work(api, tmp_path)
    monkeypatch.setattr(api_module, "_personal_close", lambda: "ask")
    assert api.on_closing() is False
    assert api.window_calls == []
    assert api._events[-1]["type"] == "close_ask"


def test_keep_working_hides_the_window_and_the_work_goes_on(api, tmp_path, monkeypatch):
    project = with_work(api, tmp_path)
    monkeypatch.setattr(api_module, "_personal_close", lambda: "keep")
    assert api.on_closing() is False
    assert api.window_calls == ["hide"]
    assert api._hidden is True
    assert project.conversations["c1"]["state"] == "working"


def test_the_page_answers_keep_stop_or_cancel(api, tmp_path):
    with_work(api, tmp_path)
    assert api.call("close_answer", {"choice": "cancel"}) == {"ok": True}
    assert api.window_calls == [] and api._hidden is False
    assert api.call("close_answer", {"choice": "keep"}) == {"ok": True}
    assert api.window_calls == ["hide"]
    refused = api.call("close_answer", {"choice": "quit"})
    assert refused["ok"] is False


def test_stop_ends_the_work_and_the_window_closes(api, tmp_path, monkeypatch):
    with_work(api, tmp_path)
    closed = []
    monkeypatch.setattr(api, "_shutdown", lambda: closed.append(True))
    monkeypatch.setattr(api_module, "_personal_close", lambda: "stop")
    assert api.on_closing() is True
    assert closed == [True]
    assert (
        "destroy" not in api.window_calls
    )  # The window is closing already; it is not asked again.


def test_a_show_that_comes_after_the_end_does_nothing(api):
    api._leaving = True
    api.show()
    assert api.window_calls == []


def test_a_hidden_window_with_nothing_to_do_ends_after_the_limit(api, tmp_path):
    api._hidden = True
    api._seen -= 1000
    api._idle(limit=600, step=0)
    assert api.window_calls == ["destroy"]
    assert api._leaving is True


def test_a_hidden_window_keeps_while_work_runs(api, tmp_path):
    with_work(api, tmp_path)
    api._hidden = True
    api._seen -= 1000
    # The watch only ends a window that has nothing to do: this is the check it makes.
    assert api.working() is True


def test_work_ending_while_hidden_is_noticed_and_restarts_the_limit(api, tmp_path, monkeypatch):
    project = with_work(api, tmp_path)
    api._hidden = True
    sent = []
    monkeypatch.setattr(
        api_module.notify.Notifier, "window_ended", lambda self, result=None: sent.append(result)
    )
    api._emit({"type": "finished", "conversation": "c1", "reason": "end_turn"})
    assert len(sent) == 1
    assert project.conversations["c1"]["state"] == "working"  # The notice does not change the work.


def test_the_notice_at_the_end_says_how_the_tests_went(api, tmp_path, monkeypatch):
    with_work(api, tmp_path)
    api._hidden = True
    sent = []
    monkeypatch.setattr(
        api_module.notify.Notifier, "_send", lambda self, text, **_kw: sent.append(text)
    )
    passed = {"_meta": {"anka": {"tests": "passed", "testsPassed": 12}}}
    api._emit({"type": "finished", "conversation": "c1", "reason": "end_turn"})
    api._emit(
        {"type": "finished", "conversation": "c1", "reason": "end_turn"}
        | api_module._tests_of(passed)
    )
    api._emit(
        {"type": "finished", "conversation": "c1", "reason": "end_turn"}
        | api_module._tests_of({"_meta": {"anka": {"tests": "failed", "testsPassed": 3}}})
    )
    assert sent == [
        api_module.notify.sentence(api_module.notify.DONE),
        api_module.notify.sentence(api_module.notify.Result("done", "passed", 12)),
        api_module.notify.sentence(api_module.notify.Result("done", "failed")),
    ]
    # Anything else in the answer is not taken as a result.
    assert api_module._tests_of({"_meta": {"anka": {"tests": "maybe"}}}) == {}
    assert api_module._tests_of({"_meta": "x"}) == {}
    assert api_module._tests_of({"_meta": {"anka": {"tests": "passed", "testsPassed": True}}}) == {
        "tests": "passed",
        "tests_passed": 0,
    }


def test_showing_again_opens_the_folder_the_second_start_named(api, tmp_path):
    folder = tmp_path / "other"
    folder.mkdir()
    api._hidden = True
    api.show(str(folder))
    assert api._hidden is False
    assert api.window_calls == ["show"]
    assert any(event["type"] == "projects" for event in api._events)


def test_a_relative_folder_from_a_second_start_is_ignored(api):
    api.show("relative/folder")
    assert api.window_calls == ["show"]


def test_update_is_refused_while_work_runs_and_not_started_by_the_page(api, tmp_path, monkeypatch):
    with_work(api, tmp_path)
    started = []
    monkeypatch.setattr(api, "_run_update", lambda: started.append(True))
    answer = api.call("update_now", {})
    assert answer["ok"] is False
    assert started == []


def test_update_now_runs_the_console_update_and_says_how_it_went(api, monkeypatch):
    def fake_update(console, *args, **kwargs):
        console.print("Updated: 0.1 → 0.2")
        return 0

    monkeypatch.setattr(update, "update", fake_update)
    api._run_update()
    done = api._events[-1]
    assert done["type"] == "update_done"
    assert done["ok"] is True
    assert done["text"] == "Updated: 0.1 → 0.2"


def test_a_failed_update_is_reported_without_restart(api, monkeypatch):
    def broken(console, *args, **kwargs):
        raise OSError("no network")

    monkeypatch.setattr(update, "update", broken)
    api._run_update()
    assert api._events[-1] == {"type": "update_done", "ok": False, "text": ""}


def test_restart_is_refused_while_work_runs(api, tmp_path, monkeypatch):
    with_work(api, tmp_path)
    launched = []
    monkeypatch.setattr(api_module.subprocess, "Popen", lambda *a, **k: launched.append(a))
    assert api.call("restart", {})["ok"] is False
    assert launched == []


def test_newer_version_is_offered_as_the_console_says_it(api, monkeypatch):
    monkeypatch.setattr(update, "window_line", lambda setting: "Anka Code 9.0 is out")
    assert api.call("update_state", {}) == {"ok": True, "newer": True}
    monkeypatch.setattr(update, "window_line", lambda setting: "")
    assert api.call("update_state", {}) == {"ok": True, "newer": False}


def _ask_with(port, token):
    import json
    import socket

    with socket.create_connection(("127.0.0.1", port), 3) as conn:
        conn.sendall(json.dumps({"token": token, "folder": ""}).encode() + b"\n")
        return conn.makefile("rb").readline()


def test_the_keeper_answers_a_second_start_with_the_token_only(tmp_path):
    import json

    shown = []
    keeper = Keeper(lambda folder: shown.append(folder))
    keeper.start()
    try:
        assert ask_shown(str(tmp_path)) is True
        until = time.monotonic() + 5  # It answers first and shows then.
        while not shown and time.monotonic() < until:
            time.sleep(0.01)
        assert shown == [str(tmp_path)]
        # A wrong token is never answered and shows nothing.
        port = json.loads(lock_path().read_text(encoding="utf-8"))["port"]
        assert _ask_with(port, "not-the-token") == b""
        assert shown == [str(tmp_path)]
    finally:
        keeper.stop()
    assert not lock_path().exists()


def test_the_lock_is_readable_by_its_owner_only(tmp_path):
    keeper = Keeper(lambda folder: None)
    keeper.start()
    try:
        if sys.platform != "win32":
            assert lock_path().stat().st_mode & 0o077 == 0
    finally:
        keeper.stop()


def test_a_left_over_lock_is_not_a_window(tmp_path):
    lock_path().parent.mkdir(parents=True, exist_ok=True)
    lock_path().write_text('{"port": 9, "token": "x"}', encoding="utf-8")
    assert ask_shown() is False


def test_run_brings_back_the_open_window_instead_of_a_second_one(tmp_path, monkeypatch):
    from anka import desktop

    created = []
    fake = types.ModuleType("webview")
    fake.create_window = lambda *a, **k: created.append(a) or FakeWindow()
    fake.start = lambda: None
    fake.errors = types.SimpleNamespace(WebViewException=RuntimeError)
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(single, "ask_shown", lambda folder="": True)
    desktop.run(None)
    assert created == []


def test_run_hooks_the_closing_event_and_ends_the_keeper(tmp_path, monkeypatch):
    from anka import desktop

    class Hooks(list):
        def __iadd__(self, handler):
            self.append(handler)
            return self

    class Events:
        closing = Hooks()

    window = FakeWindow()
    window.events = Events()
    fake = types.ModuleType("webview")
    fake.create_window = lambda *a, **k: window
    fake.start = lambda: None
    fake.errors = types.SimpleNamespace(WebViewException=RuntimeError)
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(single, "ask_shown", lambda folder="": False)
    monkeypatch.setattr(Api, "watch_idle", lambda self, *a, **k: None)
    desktop.run(None)
    assert len(window.events.closing) == 1
    assert lock_path().exists() is False


def test_the_closing_choice_is_the_users_own_setting_never_a_projects():
    from anka.cli.config.manager import PERSONAL_SETTINGS

    assert "desktop_close" in PERSONAL_SETTINGS
    assert api_module._personal_close() in ("ask", "keep", "stop")


def test_a_page_that_is_stuck_does_not_keep_the_window_open(api, tmp_path):
    with_work(api, tmp_path)
    assert api.on_closing() is False
    api._polled -= api_module.DEAF_SECONDS + 1
    assert api.on_closing() is True


def test_quitting_a_hidden_window_brings_it_back_with_the_question(api, monkeypatch, tmp_path):
    with_work(api, tmp_path)
    monkeypatch.setattr(api_module, "_personal_close", lambda: "keep")
    assert api.on_closing() is False and api._hidden
    api._events.clear()
    assert api.on_closing() is False and not api._hidden
    assert [event["type"] for event in api._events] == ["close_ask"]


def test_a_thread_that_waits_for_a_gone_page_does_not_keep_the_process():
    code = (
        "import threading; from anka.desktop import end_process; "
        "threading.Thread(target=threading.Event().wait).start(); end_process(0.1)"
    )
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0
