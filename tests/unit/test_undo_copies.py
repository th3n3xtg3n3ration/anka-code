# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a command changed comes back, whatever its size, and copies stay private and few."""

import asyncio
import errno
import json
import os
import shutil
import stat
import subprocess
import sys
import textwrap
import time
import tracemalloc
import types
from pathlib import Path

import pytest

import anka
from anka.agent import AgentEvents
from anka.agent.tools import Toolbox, TurnContext
from anka.cli import language
from anka.execution import checkpoint as checkpoints
from anka.execution import copies
from anka.execution.checkpoint import CheckpointStore
from anka.models.adapters.chat_format import tool_call
from tests.unit.test_agent import needs_commands

LARGE = 3_000_000
POSIX = os.name != "nt"


class Notes(AgentEvents):
    def __init__(self):
        self.texts = []

    def notice(self, text):
        self.texts.append(text)


class Session:
    """One console in one project; commands are functions here, so no sandbox is needed."""

    def __init__(self, root, state):
        self.root, self.events = root, Notes()
        self.store = CheckpointStore(root, state)
        self.box = Toolbox(root, self.events)
        self.new_turn()

    def new_turn(self):
        self.turn = TurnContext("auto", self.store.begin("test"))

    def command(self, change=lambda: None, before=lambda: None):
        snapshot = self.box._snapshot(self.turn)
        before()
        change()
        self.box._record_side_effects(snapshot, self.turn)
        return snapshot

    def undo(self):
        self.turn.checkpoint.finish()
        return self.store.undo()

    @property
    def folders(self):
        base = self.store.copies
        return [path for path in base.iterdir() if path.is_dir()] if base.is_dir() else []


def copied(source, target):
    """What a clone looks like from outside, for systems without them."""
    os.lseek(source, 0, os.SEEK_SET)
    with os.fdopen(os.dup(source), "rb") as content, open(target, "xb") as copy:
        shutil.copyfileobj(content, copy)
    os.lseek(source, 0, os.SEEK_SET)
    target.chmod(0o600)


def fails_with(code):
    def clone(_source, _target):
        raise OSError(code, os.strerror(code))

    return clone


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(copies, "clone", copied)
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_text("first\n", encoding="utf-8")
    (root / "large.bin").write_bytes(b"\1" * LARGE)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    session = Session(root, tmp_path / "state")
    yield session
    session.box.close()


def grow(path):
    with path.open("ab") as handle:
        handle.write(b"more")


# What comes back ---------------------------------------------------------


@pytest.mark.parametrize("change", ["write in place", "replace", "delete", "shorten", "rename"])
def test_a_large_file_comes_back(session, change):
    large = session.root / "large.bin"
    large.chmod(0o755)
    before = large.read_bytes()

    def command():
        if change == "write in place":  # A hard link would change with it.
            with large.open("r+b") as handle:
                handle.seek(1_500_000)
                handle.write(b"xx")
        elif change == "replace":
            (session.root / "new").write_bytes(b"\2" * LARGE)
            os.replace(session.root / "new", large)
        elif change == "delete":
            large.unlink()
        elif change == "shorten":
            large.write_bytes(b"tiny")
        else:
            large.rename(session.root / "other.bin")

    session.command(command)
    assert "large.bin" in session.turn.checkpoint.changed
    session.undo()
    assert large.read_bytes() == before and session.events.texts == []
    assert sorted(path.name for path in session.root.glob("*.*")) == [".git", "a.txt", "large.bin"]
    assert not POSIX or stat.S_IMODE(large.stat().st_mode) == 0o755


def test_a_large_new_file_is_removed_even_without_clones(session, monkeypatch):
    monkeypatch.setattr(copies, "clone", fails_with(errno.EXDEV))
    session.command(lambda: (session.root / "made.bin").write_bytes(b"x" * LARGE))
    session.undo()
    assert not (session.root / "made.bin").exists()
    assert (session.root / "large.bin").exists()


def test_large_content_never_enters_the_turns_memory(session):
    session.command(lambda: grow(session.root / "large.bin"))
    checkpoint = session.turn.checkpoint
    assert checkpoint.changed == ["large.bin"] and checkpoint.readable == []
    assert "large.bin" not in checkpoint.before and "large.bin" not in checkpoint.after
    # Small again: now there is something to read, but still no old content.
    session.command(lambda: (session.root / "large.bin").write_bytes(b"x"))
    assert checkpoint.changed == ["large.bin"] and checkpoint.readable == []
    session.undo()
    assert (session.root / "large.bin").read_bytes() == b"\1" * LARGE


def test_undo_refuses_when_the_user_changed_a_large_file_since(session):
    large = session.root / "large.bin"
    session.command(lambda: grow(large))
    grow(large)
    with pytest.raises(RuntimeError, match="changed after the task"):
        session.undo()
    assert large.stat().st_size == LARGE + 8


def test_what_a_program_hides_behind_an_old_time_is_noticed(session):
    note = session.root / "a.txt"

    def command():
        info = note.stat()
        note.write_text("FIRST\n", encoding="utf-8")
        os.utime(note, ns=(info.st_atime_ns, info.st_mtime_ns))

    session.command(command)
    if POSIX:  # Windows has no time of the last change of any kind.
        assert session.turn.checkpoint.changed == ["a.txt"]


def test_a_file_whose_folder_gave_way_to_a_file_comes_back(session):
    folder = session.root / "folder"
    folder.mkdir()
    (folder / "b.txt").write_text("b", encoding="utf-8")

    def command():
        shutil.rmtree(folder)

    session.command(command)
    session.undo()
    assert (folder / "b.txt").read_text(encoding="utf-8") == "b"
    session.new_turn()
    session.command(lambda: (shutil.rmtree(folder), folder.write_text("x", encoding="utf-8")))
    assert session.turn.checkpoint.changed == ["folder", "folder/b.txt"]


@pytest.mark.skipif(not POSIX, reason="folders have no such time there")
def test_undo_does_not_delete_a_file_that_a_rule_of_git_hid(session):
    folder = session.root / "logs"
    folder.mkdir()
    (folder / "mine.log").write_text("mine", encoding="utf-8")
    (session.root / ".gitignore").write_text("*.log\n", encoding="utf-8")
    time.sleep(0.05)

    def command():
        (session.root / ".gitignore").write_text("", encoding="utf-8")
        grow(folder / "mine.log")

    session.command(command)
    assert session.turn.checkpoint.changed == []


def test_an_undo_cut_short_can_be_repeated(session, monkeypatch):
    session.command(lambda: [grow(session.root / name) for name in ("a.txt", "large.bin")])
    session.turn.checkpoint.finish()
    real, calls = checkpoints.put_back, []

    def put_back(copy, target, mode):
        calls.append(target.name)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "full")
        real(copy, target, mode)

    monkeypatch.setattr(checkpoints, "put_back", put_back)
    with pytest.raises(OSError, match="full"):
        session.store.undo()
    session.store.undo()
    assert (session.root / "a.txt").read_text(encoding="utf-8") == "first\n"
    assert (session.root / "large.bin").stat().st_size == LARGE


def test_undo_changes_nothing_when_an_old_file_is_gone(session):
    session.command(lambda: [grow(session.root / name) for name in ("a.txt", "large.bin")])
    checkpoint = session.turn.checkpoint
    next(checkpoint.directory.glob("*.large")).unlink()
    with pytest.raises(RuntimeError, match="large.bin is gone"):
        session.undo()
    assert (session.root / "a.txt").read_bytes() == b"first\nmore"


@needs_commands
async def test_a_command_the_user_stopped_can_be_undone(session):
    arguments = {"command": "echo more >> a.txt; echo x > ready; sleep 30", "access": "write"}
    call = session.box.call(tool_call("run_command", arguments), session.turn)
    task = asyncio.ensure_future(call)
    while not (session.root / "ready").exists():
        assert not task.done()
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert session.turn.checkpoint.changed == ["a.txt", "ready"]


# Copies ------------------------------------------------------------------


def test_only_changed_files_are_read_again(session, monkeypatch):
    opened, real = [], os.open

    def watched(path, flags, *more, **others):
        if str(path).startswith(str(session.root)):
            opened.append(os.path.basename(path))
        return real(path, flags, *more, **others)

    session.command()
    monkeypatch.setattr(copies.os, "open", watched)
    session.command()
    assert opened == []
    grow(session.root / "a.txt")
    session.command()
    assert opened == ["a.txt"]


def test_copying_a_large_project_takes_little_memory(session):
    for number in range(300):
        (session.root / f"{number}.txt").write_bytes(bytes([number % 250]) * 100_000)
    tracemalloc.start()
    try:
        snapshot = session.command()
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(snapshot.kept) == 302 and peak < 6_000_000
    assert session.box._copies.content(snapshot.kept["7.txt"]) == bytes([7]) * 100_000


def test_copies_are_private_and_never_of_secrets_links_or_pipes(session, tmp_path):
    (session.root / ".env.local").write_text("TOKEN=1", encoding="utf-8")
    (session.root / "server.pem").write_text("TOKEN=2", encoding="utf-8")
    if POSIX:
        (tmp_path / "outside").write_text("TOKEN=3", encoding="utf-8")
        (session.root / "link").symlink_to(tmp_path / "outside")
        shutil.rmtree(session.root / ".git")  # Git would not list the pipe.
        os.mkfifo(session.root / "pipe")
        (session.root / "large.bin").chmod(0o644)
    snapshot = session.command()
    assert sorted(snapshot.kept) == ["a.txt", "large.bin"]
    (folder,) = session.folders
    assert session.root not in folder.parents
    files = list(folder.iterdir())
    assert len(files) == 2 and all(b"TOKEN" not in path.read_bytes() for path in files)
    if POSIX:
        assert {stat.S_IMODE(path.stat().st_mode) for path in files} == {0o600}
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE(folder.parent.stat().st_mode) == 0o700


@pytest.mark.skipif(not POSIX, reason="needs links")
def test_a_file_that_became_a_link_is_named(session):
    note = session.root / "a.txt"
    session.command(lambda: (note.unlink(), note.symlink_to("large.bin")))
    assert session.turn.checkpoint.changed == []
    assert session.events.texts == ["Not covered by /undo: a.txt"]


def test_copies_go_with_the_session(session):
    session.command()
    assert len(session.folders) == 1
    session.box.close()
    assert list(session.store.copies.iterdir()) == []
    session.command(lambda: grow(session.root / "large.bin"))  # And it can go on.
    assert session.turn.checkpoint.changed == ["large.bin"]


@pytest.mark.skipif(not POSIX, reason="kills a process")
def test_copies_of_a_crashed_session_go_at_the_next_start_and_others_stay(session, tmp_path):
    script = """
        import sys, time
        from pathlib import Path
        from anka.execution.copies import FileCopies
        copies = FileCopies(Path(sys.argv[2]))
        copies.refresh(Path(sys.argv[1]), ["a.txt"])
        print("ready", flush=True)
        time.sleep(60)
    """
    process = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(script), str(session.root), session.store.copies],
        stdout=subprocess.PIPE,
        cwd=Path(anka.__file__).parents[1],
    )
    try:
        assert process.stdout.readline() == b"ready\n"
        session.command()
        assert len(session.folders) == 2  # Nobody takes the copies of a running session.
        session.store.clear_abandoned()
        assert len(session.folders) == 2
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
    session.store.clear_abandoned()
    assert len(session.folders) == 1
    session.command(lambda: grow(session.root / "a.txt"))
    session.undo()
    assert (session.root / "a.txt").read_text(encoding="utf-8") == "first\n"


@pytest.mark.skipif(not POSIX, reason="open files cannot be deleted there")
def test_copies_that_someone_deleted_are_made_again(session):
    session.command()
    shutil.rmtree(session.folders[0])
    session.command(lambda: grow(session.root / "large.bin"))
    session.undo()
    assert (session.root / "large.bin").stat().st_size == LARGE


def test_a_long_session_does_not_pile_up_copies(session, monkeypatch):
    monkeypatch.setattr(copies, "MAX_PACKED_BYTES", 10_000)
    note = session.root / "a.txt"
    for number in range(20):
        note.write_bytes(bytes([number]) * 4_000)
        session.command(lambda: grow(session.root / "large.bin"))
        (folder,) = session.folders
        assert (folder / "pack").stat().st_size <= 2.5 * 10_000
        assert len(list(folder.glob("*.clone"))) == 1
    session.command(lambda: note.write_bytes(b""))
    session.undo()
    assert note.read_bytes() == bytes([0]) * 4_000 or note.read_bytes() == bytes([19]) * 4_000


# When something goes wrong -----------------------------------------------


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EIO])
def test_a_failed_clone_ends_nothing_and_is_told(session, monkeypatch, code):
    monkeypatch.setattr(copies, "clone", fails_with(code))
    session.command()
    assert session.events.texts == []  # Only what a command changes matters.
    session.command(lambda: [grow(session.root / name) for name in ("a.txt", "large.bin")])
    assert session.turn.checkpoint.changed == ["a.txt"]
    assert session.events.texts == [
        "Not covered by /undo, because there was no room for a copy: large.bin"
    ]
    session.undo()
    assert (session.root / "large.bin").stat().st_size == LARGE + 4


def test_without_clones_large_files_are_named_and_others_still_covered(session, monkeypatch):
    monkeypatch.setattr(copies, "clone", fails_with(errno.EXDEV))
    (session.root / "middle.bin").write_bytes(b"m" * 900_000)
    names = ("a.txt", "large.bin", "middle.bin")
    monkeypatch.setattr(language._Current, "code", "tr")
    session.command(lambda: [grow(session.root / name) for name in names])
    assert session.turn.checkpoint.changed == ["a.txt", "middle.bin"]
    assert session.events.texts == ["/undo için çok büyük: large.bin"]
    session.undo()
    assert (session.root / "middle.bin").stat().st_size == 900_000


def test_copies_leave_half_of_the_free_space_alone(session, monkeypatch):
    usage = types.SimpleNamespace(free=2 * LARGE - 2)
    monkeypatch.setattr(copies.shutil, "disk_usage", lambda _path: usage)
    snapshot = session.command()
    assert list(snapshot.kept) == ["a.txt"]
    assert snapshot.missing["large.bin"].reason == copies.NO_ROOM


def test_a_disk_that_fills_up_while_copying_leaves_no_half_content(session, monkeypatch):
    class Full:
        def __init__(self, pack):
            self.pack = pack

        def write(self, data):
            return self.pack.write(data[:3])

        def __getattr__(self, name):
            return getattr(self.pack, name)

    session.command()
    grow(session.root / "a.txt")
    session.box._copies._pack = Full(session.box._copies._pack)
    session.command(lambda: grow(session.root / "a.txt"))
    assert session.turn.checkpoint.changed == []
    assert "no room" in session.events.texts[0]


def test_a_state_folder_that_cannot_be_written_ends_no_command(session):
    session.store.copies.parent.write_text("in the way", encoding="utf-8")
    session.command(lambda: grow(session.root / "a.txt"))
    assert session.turn.checkpoint.changed == []
    assert "no room" in session.events.texts[0]


def test_a_full_disk_while_recording_ends_no_command(session, monkeypatch):
    def full(*_arguments):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(checkpoints, "copy_file", full)
    session.command(lambda: [grow(session.root / name) for name in ("a.txt", "large.bin")])
    assert session.turn.checkpoint.changed == ["a.txt"]
    assert "no room" in session.events.texts[0] and "large.bin" in session.events.texts[0]


@pytest.mark.parametrize("name", ["a.txt", "large.bin"])
@pytest.mark.parametrize("times", [1, 99])
def test_a_file_that_changes_while_it_is_copied(session, monkeypatch, name, times):
    path, left = session.root / name, [times]

    def interfere():
        if left[0]:
            left[0] -= 1
            grow(path)

    real_read = os.read

    def read(handle, size):
        data = real_read(handle, size)
        interfere()
        return data

    def clone(source, target):
        copied(source, target)
        interfere()

    if name == "a.txt":
        monkeypatch.setattr(copies, "os", types.SimpleNamespace(**{**vars(os), "read": read}))
    else:
        monkeypatch.setattr(copies, "clone", clone)
    snapshot = session.box._snapshot(session.turn)
    if times == 1:  # Copied again, as a whole.
        now = path.read_bytes()
        path.write_bytes(b"")
        session.box._record_side_effects(snapshot, session.turn)
        session.undo()
        assert path.read_bytes() == now
    else:
        assert name not in snapshot.kept and snapshot.missing[name].reason == copies.BUSY
        session.box._record_side_effects(snapshot, session.turn)
        assert session.turn.checkpoint.changed == []


# Room for old checkpoints ------------------------------------------------


def test_large_files_in_checkpoints_are_bounded_and_a_gap_is_told(session, monkeypatch):
    monkeypatch.setattr(checkpoints, "MAX_LARGE_BYTES", 2 * LARGE + 1_000)
    ids = []
    for _number in range(4):
        session.command(lambda: grow(session.root / "large.bin"))
        session.turn.checkpoint.finish()
        ids.append(session.turn.checkpoint.id)
        session.new_turn()
    assert [path.name for path in session.store._list()] == ids[2:]
    with pytest.raises(RuntimeError, match="oldest requests"):
        session.store.undo_all(ids[1:])
    assert (session.root / "large.bin").stat().st_size == LARGE + 16
    session.store.undo_all(ids[2:])
    assert (session.root / "large.bin").stat().st_size == LARGE + 8


def test_making_room_never_takes_the_turn_that_just_ended(session, monkeypatch):
    monkeypatch.setattr(checkpoints, "MAX_LARGE_BYTES", 1_000)
    session.command(lambda: grow(session.root / "large.bin"))
    newer = session.store.directory / f"{time.time_ns():020d}-abcdef"  # Of another console.
    newer.mkdir()
    (newer / "0.large").write_bytes(b"x" * LARGE)
    session.undo()
    assert not newer.exists()
    assert (session.root / "large.bin").stat().st_size == LARGE


def test_a_checkpoint_of_an_earlier_version_can_be_undone(session):
    session.command(lambda: grow(session.root / "a.txt"))
    manifest = session.turn.checkpoint.directory / "manifest.json"
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    for entry in stored["files"]:
        del entry["before"]
    manifest.write_text(json.dumps(stored), encoding="utf-8")
    session.store.undo()
    assert (session.root / "a.txt").read_text(encoding="utf-8") == "first\n"


# Real clones -------------------------------------------------------------


@pytest.fixture
def real_clones(tmp_path):
    (tmp_path / "x").write_bytes(b"x")
    handle = os.open(tmp_path / "x", os.O_RDONLY)
    try:
        copies.clone(handle, tmp_path / "y")
    except OSError:
        if os.environ.get("ANKA_TEST_CLONES"):
            raise  # Here it is known to have them.
        pytest.skip("this file system has no clones")
    finally:
        os.close(handle)


def test_a_clone_takes_no_space_and_is_private(real_clones, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    large = root / "large.bin"
    large.write_bytes(os.urandom(50_000_000))
    large.chmod(0o444)
    if sys.platform == "darwin":
        os.chflags(large, stat.UF_IMMUTABLE)
    session = Session(root, tmp_path / "state")
    free = shutil.disk_usage(tmp_path).free
    started = time.perf_counter()
    session.box._snapshot(session.turn)
    assert time.perf_counter() - started < 5
    # Other programs use the disk as well.
    assert free - shutil.disk_usage(tmp_path).free < 40_000_000
    (clone,) = session.folders[0].glob("*.clone")
    assert stat.S_IMODE(clone.stat().st_mode) == 0o600
    if sys.platform == "darwin":
        os.chflags(large, 0)
    session.box.close()
    assert session.folders == []
