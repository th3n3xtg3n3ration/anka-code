# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Private conversations, deleting a saved conversation, and the output of `!!` commands."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time

import pytest

from anka.agent.events import Decision
from anka.cli.capture import HALF_LIMIT, Capture
from anka.conversation import private
from anka.conversation.forget import forget
from anka.conversation.session import ConversationTurn, SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.workspace import config_root
from tests.scripted import call
from tests.unit.test_say_it import asks, shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811

SECRET = "sk-" + "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"


def stored(manager, workspace, request, title=""):
    manager.start_new()
    session = manager.get_or_create_session()
    session.workspace, session.title = str(workspace), title
    session.add_turn(ConversationTurn("turn-1", request, "Done."))
    manager.save_session(session)
    return session.session_id


def why_line(session):
    return json.dumps({"session": session, "request": "x", "files": {}}) + "\n"


def wait_until_done(box, seconds=60):
    deadline = time.monotonic() + seconds
    while not box.done():
        assert time.monotonic() < deadline, "the command did not end"
        time.sleep(0.05)


def test_delete_removes_the_file_the_results_and_its_why_lines(tmp_path):
    manager = SessionManager(tmp_path / "sessions")
    gone = stored(manager, "/p", "fix the parser", title="Parser")
    kept = stored(manager, "/p", "other work")
    manager.resume(gone)
    result = manager.keep_result("a long result of " + gone)
    assert manager.read_result(result)

    record = config_root() / "why"
    record.mkdir(parents=True, exist_ok=True)
    (record / "p.jsonl").write_text(
        why_line(gone) + why_line(kept) + "not json\n", encoding="utf-8"
    )

    manager.remove(gone)

    assert not (tmp_path / "sessions" / f"{gone}.json").exists()
    assert not (tmp_path / "sessions" / gone).exists()
    assert (tmp_path / "sessions" / f"{kept}.json").is_file()
    lines = (record / "p.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines == [why_line(kept).strip(), "not json"]


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_delete_removes_a_link_and_not_what_it_points_to(tmp_path):
    manager = SessionManager(tmp_path / "sessions")
    sid = stored(manager, "/p", "one")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("not yours", encoding="utf-8")
    (tmp_path / "sessions" / sid).symlink_to(outside, target_is_directory=True)

    manager.remove(sid)

    assert (outside / "keep.txt").read_text(encoding="utf-8") == "not yours"
    assert not (tmp_path / "sessions" / sid).is_symlink()


def test_a_deleted_conversation_leaves_none_of_its_words(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    manager = SessionManager()
    gone = stored(manager, root.resolve(), "fix the zebra\nin two lines")
    kept = stored(manager, root.resolve(), "other work")
    store = CheckpointStore(root)
    turn = store.begin("fix the zebra in two lines")
    turn.write("a.txt", b"two\n")
    turn.finish()
    history = config_root() / "history"
    history.write_text(
        "\n# 2026-12-27\n+fix the zebra\n+in two lines\n\n# 2026-12-27\n+other work\n",
        encoding="utf-8",
    )
    forget(manager, gone)
    left = [path for path in config_root().rglob("*") if path.is_file()]
    assert left and not any(b"zebra" in path.read_bytes() for path in left)
    assert "+other work" in history.read_text(encoding="utf-8")
    assert manager.info(kept) is not None
    store.undo()  # The change itself can still be taken back.
    assert (root / "a.txt").read_bytes() == b"one\n"


def test_info_names_a_conversation_and_an_unknown_id_is_none(tmp_path):
    manager = SessionManager(tmp_path / "sessions")
    sid = stored(manager, "/p", "fix the parser", title="Parser")
    assert manager.info(sid).title == "Parser"
    assert manager.info("session-missing") is None
    with pytest.raises(ValueError):
        manager.info("../etc")


def test_a_private_folder_goes_when_it_ends_and_twice_is_fine(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    folder = private.PrivateFolder()
    assert folder.folder.parent == tmp_path and folder.folder.name.startswith(private.PREFIX)
    (folder.folder / "result.txt").write_text("secret", encoding="utf-8")
    folder.end()
    folder.end()
    assert not folder.folder.exists()


@pytest.mark.skipif(os.name == "nt", reason="a process is only checked on POSIX")
def test_a_folder_of_a_console_that_is_gone_is_removed_at_the_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    stale = tmp_path / f"{private.PREFIX}stale"
    stale.mkdir()
    (stale / private.OWNER).write_text(str(_dead_pid()), "ascii")
    live = tmp_path / f"{private.PREFIX}live"
    live.mkdir()
    (live / private.OWNER).write_text(str(os.getpid()), "ascii")
    other = tmp_path / "anka-other"
    other.mkdir()

    assert private.clear_stale() == 1
    assert not stale.exists()
    assert live.exists() and other.exists()


def _dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_output_of_a_command_is_masked_and_cut(tmp_path):
    script = tmp_path / "talk.py"
    script.write_text(
        f"print('{SECRET}')\nprint('a' * 60000)\nprint('z' * 60000)\n", encoding="utf-8"
    )
    box = Capture(f'"{sys.executable}" "{script}"', tmp_path)
    box.start()
    wait_until_done(box)
    text = box.text()
    assert box.code() == 0
    assert SECRET not in text
    assert "left out" in text or "…" in text
    assert len(text) <= 2 * HALF_LIMIT + 200
    assert text.rstrip().endswith("z" * 100)


def test_the_exit_code_of_a_command_is_kept(tmp_path):
    script = tmp_path / "quit.py"
    script.write_text("import sys\nprint('bye')\nsys.exit(3)\n", encoding="utf-8")
    box = Capture(f'"{sys.executable}" "{script}"', tmp_path)
    box.start()
    wait_until_done(box)
    assert box.code() == 3
    assert box.text().strip() == "bye"


@pytest.mark.skipif(os.name == "nt", reason="the stop kills a process group on POSIX")
def test_stopping_a_command_ends_it(tmp_path):
    box = Capture("sleep 30", tmp_path)
    box.start()
    box.stop()
    wait_until_done(box, seconds=20)
    assert box.code() != 0


def test_a_private_conversation_leaves_nothing_on_disk(shell, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    shell.run("/new private")
    folder = shell.agent.private.folder
    assert folder.is_dir() and shell.screen.in_private
    shell.agent.sessions.get_or_create_session().add_turn(
        ConversationTurn("turn-1", "uniqueword-kestrel", "")
    )
    shell.agent.sessions.save_session(shell.agent.sessions.get_or_create_session())
    shell.agent.sessions.keep_result("uniqueword-kestrel")
    assert shell.agent.toolbox.notes is None
    with pytest.raises(RuntimeError, match="not kept in a private conversation"):
        asyncio.run(shell.handle("/remember a note"))

    shell.run("/new")

    assert not folder.exists()
    assert not shell.screen.in_private
    for path in config_root().rglob("*"):
        if path.is_file():
            assert b"uniqueword-kestrel" not in path.read_bytes(), path


def test_resume_delete_asks_once_and_deletes_only_on_yes(shell):  # noqa: F811
    shell.handlers["/resume"] = shell._command_resume  # The fixture stubs it out.
    manager = shell.agent.sessions
    sid = stored(manager, shell.root_path, "delete me please", title="Doomed")
    manager.start_new()
    shell.answer = ""
    shell.run(f"/resume delete {sid}")
    assert (manager.storage_dir / f"{sid}.json").is_file()
    assert len(shell.questions) == 1
    assert "Doomed" in shell.questions[0][0]

    shell.answer = "yes"
    shell.run(f"/resume delete {sid}")
    assert not (manager.storage_dir / f"{sid}.json").exists()


def test_resume_delete_of_the_open_conversation_is_refused(shell):  # noqa: F811
    shell.handlers["/resume"] = shell._command_resume  # The fixture stubs it out.
    manager = shell.agent.sessions
    sid = stored(manager, shell.root_path, "open one")
    manager.resume(sid)
    with pytest.raises(RuntimeError, match="open now"):
        asyncio.run(shell.handle(f"/resume delete {sid}"))
    assert (manager.storage_dir / f"{sid}.json").is_file()


def test_bang_bang_keeps_the_output_and_offers_it_once(shell):  # noqa: F811
    output = shell.run("!!echo the-visible-line")
    assert "the-visible-line" in output
    assert "/attach" in output
    assert shell.screen.take_offer() is True
    assert shell.screen.take_offer() is False
    assert shell._to_send is not None and "the-visible-line" in shell._to_send[1]


def test_a_plain_bang_runs_on_the_terminal_and_offers_nothing(shell, monkeypatch):  # noqa: F811
    ran = []

    async def with_terminal(run):
        ran.append(True)
        return run()

    monkeypatch.setattr(shell.screen, "with_terminal", with_terminal)
    shell.run("!true")
    assert ran == [True]
    assert shell._offered is None


def test_a_request_of_a_private_conversation_is_nowhere_while_it_runs_and_after(
    shell, tmp_path, monkeypatch
):  # noqa: F811
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    word, seen = "kestrelword", []

    def holding():
        places = [config_root(), shell.root_path, tmp_path / "tmp"]
        files = [path for place in places for path in place.rglob("*") if path.is_file()]
        return [path for path in files if word.encode() in path.read_bytes()]

    async def approve(_approval):
        seen.extend(holding())
        return Decision(True)

    monkeypatch.setattr(shell.view, "approve", approve)
    asks([[call("write_file", path="b.txt", content="new\n")], f"Done, {word}."], shell)
    shell.run("/new private")
    folder = shell.agent.private.folder
    shell.run(f"write b.txt about {word}")
    assert (shell.root_path / "b.txt").read_text(encoding="utf-8") == "new\n"
    assert all(folder in path.parents for path in [*seen, *holding()])
    shell.run("/new")
    assert holding() == []
    assert shell.last_request == ("", "")
