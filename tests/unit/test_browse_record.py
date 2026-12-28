# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The watch record of browser steps: addresses without queries, pictures kept or left out, caps."""

from __future__ import annotations

import base64
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.agent import browse, browse_record
from anka.agent.browse_record import Gate, StepRecorder, address_of, has_password
from anka.conversation.session import SessionManager

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40


class FakeClient:
    """Answers the one call that takes a picture, as the real DevTools client does."""

    def call(self, method, params):
        assert method == "Page.captureScreenshot"
        return {"data": base64.b64encode(PNG).decode("ascii")}


def test_an_address_keeps_no_query_fragment_or_user_name():
    assert address_of("https://user:pw@example.org:8443/a/b?token=secret#frag") == (
        "https://example.org:8443/a/b"
    )
    assert address_of("not an address") == ""
    assert address_of("file:///tmp/x.html?q=1") == ""  # No host: nothing to show as an address.


def test_a_step_is_written_with_its_picture_and_read_back(tmp_path: Path):
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add("click", "https://example.org/a?x=1", "Clicked 3.\n", PNG)
    recorder.add("read", "https://example.org/a?x=2", "Read.", None)
    steps = recorder.steps()
    assert [s["n"] for s in steps] == [1, 2]
    assert steps[0]["address"] == "https://example.org/a"
    assert steps[0]["note"] == "Clicked 3."
    assert recorder.picture(1) == PNG
    assert recorder.picture(2) is None  # No picture was given, none is invented.
    assert recorder.picture(99) is None


def test_the_steps_are_capped_by_number_and_the_oldest_go(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(browse_record, "MAX_STEPS", 3)
    recorder = StepRecorder(tmp_path / "s.browse")
    for number in range(5):
        recorder.add("open", f"https://example.org/{number}", "", PNG)
    assert [s["n"] for s in recorder.steps()] == [3, 4, 5]
    assert not (tmp_path / "s.browse" / "000001.png").exists()
    assert recorder.picture(5) == PNG


def test_the_pictures_are_capped_in_bytes_and_the_newest_always_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(browse_record, "MAX_BYTES", 100)
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add("open", "https://example.org/1", "", PNG + b"a" * 60)
    recorder.add("open", "https://example.org/2", "", PNG + b"b" * 60)
    assert [s["n"] for s in recorder.steps()] == [2]
    recorder.add("open", "https://example.org/3", "", b"z" * 500)  # Bigger than the cap alone.
    assert [s["n"] for s in recorder.steps()] == [3]


def test_a_broken_index_starts_a_new_record(tmp_path: Path):
    folder = tmp_path / "s.browse"
    folder.mkdir()
    (folder / "steps.json").write_text("{ not json", encoding="utf-8")
    recorder = StepRecorder(folder)
    assert recorder.steps() == []
    recorder.add("open", "https://example.org/", "", None)
    assert [s["n"] for s in recorder.steps()] == [1]


def test_an_interrupted_write_keeps_the_old_record(tmp_path: Path, monkeypatch):
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add("open", "https://example.org/1", "first", None)

    def broken(target, data):
        raise OSError("disk full")

    monkeypatch.setattr(browse_record, "atomic_write", broken)
    with pytest.raises(OSError):
        recorder.add("open", "https://example.org/2", "second", None)
    assert [s["note"] for s in recorder.steps()] == ["first"]


def test_deleting_the_record_removes_its_folder(tmp_path: Path):
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add("open", "https://example.org/", "", PNG)
    recorder.delete()
    assert not (tmp_path / "s.browse").exists()


def test_deleting_a_conversation_deletes_its_steps(tmp_path: Path):
    manager = SessionManager(tmp_path)
    folder = tmp_path / "session-abc12345.browse"
    StepRecorder(folder).add("open", "https://example.org/", "", PNG)
    (tmp_path / "session-abc12345.json").write_text("{}", encoding="utf-8")
    manager.remove("session-abc12345")
    assert not folder.exists()


def test_a_password_field_means_no_picture(tmp_path: Path):
    assert has_password([{"id": 1}, {"id": 2, "password": True}])
    assert not has_password([{"id": 1, "password": False}, {"id": 2}])
    browsing = browse.Browsing("chrome", lambda path: True)
    browsing.recorder = StepRecorder(tmp_path / "s.browse")
    browsing.page = SimpleNamespace(client=FakeClient())
    browsing.url = "https://example.org/login?next=/home"
    browsing.items = [{"id": 1, "password": True}]
    browsing._record("type", "Typed.", None)
    browsing.items = []
    browsing._record("click", "Clicked.", None)
    steps = browsing.recorder.steps()
    assert [s["picture"] for s in steps] == ["", "000002.png"]
    assert steps[0]["address"] == "https://example.org/login"
    assert browsing.recorder.picture(2) == PNG


def test_a_paused_gate_holds_until_it_goes_on_or_the_work_stops():
    gate = Gate()
    assert not gate.paused
    gate.pause()
    assert gate.paused
    stop = threading.Event()
    stop.set()
    gate.wait(stop)  # Stopped while paused: it returns at once, it does not hang.
    gate.go_on()
    assert not gate.paused
    gate.wait(None)  # Going on: no wait.


class PlayClient:
    """Answers the calls that a played page makes: its listing, its address and a picture."""

    def __init__(self, items, url):
        self.items = items
        self.url = url

    def call(self, method, params):
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(PNG).decode("ascii")}
        if "location.href" in params.get("expression", ""):
            return {"result": {"value": self.url}}
        return {"result": {"value": {"items": self.items, "text": ""}}}


def test_a_played_step_is_recorded_without_a_picture_on_a_password_page(tmp_path: Path):
    from anka.agent import play

    recorder = StepRecorder(tmp_path / "s.browse")
    secret = SimpleNamespace(
        client=PlayClient([{"id": 1, "password": True}], "https://example.org/in?t=1")
    )
    play._record_watch(recorder, secret, SimpleNamespace(action="type"), True, "typed")
    plain = SimpleNamespace(client=PlayClient([], "https://example.org/home?x=2"))
    play._record_watch(recorder, plain, SimpleNamespace(action="click"), False, "missed")
    steps = recorder.steps()
    assert [s["action"] for s in steps] == ["use_page", "use_page"]
    assert [s["picture"] for s in steps] == ["", "000002.png"]
    assert steps[0]["address"] == "https://example.org/in"
    assert steps[1]["note"] == "click: not done"


def test_a_pointer_event_keeps_only_its_known_fields(tmp_path: Path):
    recorder = StepRecorder(tmp_path / "s.browse")
    event = {
        "kind": "click",
        "x": 12.5,
        "y": 7,
        "width": 800,
        "height": 600,
        "name": "Ok",
        "text": "t" * 500,
        "at": 3,
        "secret": "drop me",
        "x2": {"nested": 1},
    }
    step = recorder.add("click", "https://example.org/", "", PNG, event)
    kept = step["event"]
    assert set(kept) == {
        "kind",
        "x",
        "y",
        "width",
        "height",
        "name",
        "text",
        "at",
        "from_x",
        "from_y",
    }
    assert kept["x"] == 12.5 and len(kept["text"]) == 200
    assert "secret" not in str(recorder.steps())


def test_a_pause_from_the_window_holds_the_next_step_until_go_on(tmp_path: Path):
    folder = tmp_path / "s.browse"
    gate = Gate(folder)
    browse_record.set_paused(folder, True)  # The window wrote the flag just now.
    assert gate.paused and browse_record.paused(folder)
    stop = threading.Event()
    stop.set()
    gate.wait(stop)  # Still paused, and the work stopped: it does not hang.
    browse_record.set_paused(folder, False)
    assert not gate.paused and not browse_record.paused(folder)
    gate.pause()
    gate.go_on()  # Going on removes the flag too.
    assert not gate.paused and not (folder / browse_record.PAUSE).exists()


def test_a_private_conversation_writes_nothing_under_the_config_folder(tmp_path: Path):
    from types import SimpleNamespace

    from anka.agent.engine import Agent

    storage = tmp_path / "sessions"

    def never():
        raise AssertionError("a private conversation must not open its session")

    engine = SimpleNamespace(
        private=object(),  # start_private set it: the conversation keeps nothing.
        sessions=SimpleNamespace(storage_dir=storage, get_or_create_session=never),
    )
    assert Agent._browse_folder(engine) is None
    assert not storage.exists() and list(tmp_path.iterdir()) == []


def test_a_stale_pause_counts_as_going_on(tmp_path: Path):
    folder = tmp_path / "s.browse"
    browse_record.set_paused(folder, True, now=1000.0)
    assert browse_record.paused(folder, now=1000.0 + 29)
    assert not browse_record.paused(folder, now=1000.0 + 31)  # The window is gone: go on.
    assert not browse_record.paused(tmp_path / "none", now=1000.0)


def test_a_broken_pause_flag_counts_as_going_on(tmp_path: Path):
    folder = tmp_path / "s.browse"
    folder.mkdir()
    (folder / browse_record.PAUSE).write_text("1", encoding="utf-8")  # The old format: no time.
    assert not browse_record.paused(folder, now=5.0)
    (folder / browse_record.PAUSE).write_text("{ nope", encoding="utf-8")
    assert not browse_record.paused(folder, now=5.0)


def test_a_pause_says_who_set_it_and_when(tmp_path: Path):
    import json

    folder = tmp_path / "s.browse"
    browse_record.set_paused(folder, True, by="window", now=42.0)
    body = json.loads((folder / browse_record.PAUSE).read_text(encoding="utf-8"))
    assert body == {"by": "window", "at": 42.0}


def test_an_address_cuts_a_long_random_part_of_its_path():
    assert address_of("https://x.org/reset/abcdefghijklmnopqrstuvwxyz123456/next") == (
        "https://x.org/reset/…/next"
    )
    assert address_of("https://x.org/cart/items/12") == "https://x.org/cart/items/12"


def test_a_key_in_a_note_or_an_event_is_hidden(tmp_path: Path):
    key = "sk-abcdefghijklmnopqrstuvwxyz0123456789"
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add(
        "type",
        "https://example.org/",
        f"Typed {key}",
        None,
        {"kind": "type", "x": 1, "y": 1, "width": 10, "height": 10, "name": key, "text": key},
    )
    stored = (tmp_path / "s.browse" / "steps.json").read_text(encoding="utf-8")
    assert key not in stored
    assert "[" in stored or "…" in stored or "hidden" in stored.lower() or "*" in stored


@pytest.mark.parametrize("text", ["go on", "Go on.", "continue", "devam et", "Devam et!", "sürdür"])
def test_a_go_on_word_goes_on_and_a_sentence_does_not(text):
    assert browse_record.is_go_word(text)


@pytest.mark.parametrize("text", ["go on the cart page", "stop", "devam ettiğimi sanmıyorum", ""])
def test_a_sentence_with_other_words_is_a_request(text):
    assert not browse_record.is_go_word(text)


def test_the_console_sees_a_waiting_browser_and_can_go_on(tmp_path: Path):
    from anka.agent.tools import Toolbox

    browsing = browse.Browsing("chrome", lambda path: True)
    owner = SimpleNamespace(_browsing=browsing, _page_gate=None)
    owner.browse_waiting = lambda: Toolbox.browse_waiting(owner)
    assert not Toolbox.browse_waiting(owner)
    browsing.gate = Gate(tmp_path / "s.browse")
    browse_record.set_paused(tmp_path / "s.browse", True)
    browsing.gate.waiting = True  # A step is held here, as Gate.wait marks it.
    assert Toolbox.browse_waiting(owner)
    assert Toolbox.browse_go_on(owner)
    assert not browsing.gate.paused and not Toolbox.browse_waiting(owner)
    assert not Toolbox.browse_go_on(owner)  # Nothing waits any more.


def test_the_console_says_why_it_waits_only_while_a_browser_waits():
    from types import SimpleNamespace

    from anka.cli.shell import AnkaInteractiveShell as Shell

    waiting = [False]
    fake = SimpleNamespace(
        agent=SimpleNamespace(toolbox=SimpleNamespace(browse_waiting=lambda: waiting[0]))
    )
    shown = Shell._with_browse_line(fake, lambda: None)
    assert shown() is None  # Nothing waits: the console looks as it did.
    waiting[0] = True
    line = shown()
    assert line is not None and "paused in the window" in line.plain


def _files_under(root):
    return sorted(str(path.relative_to(root)) for path in root.rglob("*")) if root.exists() else []


async def test_a_private_conversation_leaves_the_config_folder_as_it_was(tmp_path, monkeypatch):
    from anka.agent import Agent, AgentEvents
    from anka.agent.browse_record import StepRecorder
    from tests.scripted import MODEL, ScriptedGateway

    config = tmp_path / "cfg"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    config.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    agent = Agent(ScriptedGateway("Done."), project, AgentEvents())
    before = _files_under(
        config
    )  # What the window's own start keeps is not the private conversation's.
    agent.start_private()
    try:
        await agent.run("Look at the page", model=MODEL)
        # The browse step of the conversation: no folder, so no recorder, so no step is written.
        folder = agent.toolbox.browse_folder()
        assert folder is None
        assert (StepRecorder(folder) if folder else None) is None
    finally:
        agent.end_private()
    assert _files_under(config) == before


def test_a_paused_use_page_holds_its_next_act_until_go_on(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace

    from anka.agent import play

    folder = tmp_path / "s.browse"
    browse_record.set_paused(folder, True)
    gate = Gate(folder)
    acted = []
    monkeypatch.setattr(play, "_step", lambda *args, **kwargs: acted.append(1) or (True, "ok"))
    monkeypatch.setattr(play, "_call", lambda *args, **kwargs: {})
    monkeypatch.setattr(play, "_evaluate", lambda *args, **kwargs: "")
    page = SimpleNamespace(
        client=None, result=SimpleNamespace(problems=[], blocked=[], dialog=None)
    )
    stop = threading.Event()
    threading.Timer(0.4, stop.set).start()
    report = play.run(page, [SimpleNamespace()], lambda url: url, stop, None, gate)
    assert acted == [] and report.stopped  # Paused, then stopped: the act never ran.

    browse_record.set_paused(folder, True)
    threading.Timer(0.3, lambda: browse_record.set_paused(folder, False)).start()
    report = play.run(page, [SimpleNamespace()], lambda url: url, None, None, gate)
    assert acted == [1] and not report.stopped  # Going on lets the act run.


def test_a_step_keeps_the_page_size_for_placing_the_pointer(tmp_path: Path):
    recorder = StepRecorder(tmp_path / "s.browse")
    recorder.add(
        "use_page", "https://x.org/", "click: done", None, view={"width": 1280, "height": 800}
    )
    step = recorder.steps()[-1]
    assert step["view"] == {"width": 1280.0, "height": 800.0}
    recorder.add("use_page", "https://x.org/", "click: done", None)
    assert "view" not in recorder.steps()[-1]


def test_the_page_size_is_read_or_none():
    from anka.agent import play

    assert play._view_size(None) is None  # No client: nothing to place the pointer with.


def test_a_user_taking_the_page_over_holds_the_act_and_the_page_is_looked_at_anew(
    tmp_path, monkeypatch
):
    import threading
    from types import SimpleNamespace

    from anka.agent import play, takeover

    folder = tmp_path / "s.browse"
    browse_record.set_paused(folder, True)
    gate = Gate(folder)
    acted, reads, moved = [], [], []
    monkeypatch.setattr(play, "_step", lambda *a, **k: acted.append(1) or (True, "ok"))
    monkeypatch.setattr(play, "_call", lambda *a, **k: {})
    monkeypatch.setattr(
        play, "_evaluate", lambda client, script: reads.append(script) or "https://x.org/cart"
    )
    page = SimpleNamespace(
        client=None,
        result=SimpleNamespace(problems=[], blocked=[], dialog=None),
        navigate=lambda url: moved.append(url),
    )

    def user_takes_and_gives_back():
        takeover.set_taken(folder, True)
        threading.Timer(
            0.6, lambda: (takeover.give_back(folder), browse_record.set_paused(folder, False))
        ).start()

    threading.Timer(0.3, user_takes_and_gives_back).start()
    report = play.run(page, [SimpleNamespace()], lambda url: url, None, None, gate)
    assert acted == [1] and not report.stopped
    assert moved == ["https://x.org/cart"]  # Looked at anew, at the address the step was at.
    assert (
        reads[0] == "location.href"
    )  # Only the address is read, and nothing of the page while the user has it.
    assert reads.count("location.href") == 1
    assert takeover.read_where(folder) is None  # The address is kept only while the step waits.
