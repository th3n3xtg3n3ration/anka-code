# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Taking back one earlier request keeps the later ones, or changes nothing at all."""

import asyncio
import json
import os
import random
import subprocess
from io import StringIO
from types import SimpleNamespace

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli import shell as shell_module
from anka.cli.shell import AnkaInteractiveShell
from anka.cli.ui.composer import TerminalComposer
from anka.execution import takeback
from anka.execution.checkpoint import CheckpointStore
from tests.scripted import MODEL

POSIX = os.name != "nt"
FILES = ["f0.txt", "f1.txt", "f2.txt"]


def workspace(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root, CheckpointStore(root, tmp_path / "state")


def request(store, description, edits):
    """One request, written the way an agent turn writes: through a rolling checkpoint."""
    checkpoint = store.begin(description)
    for relative, content in edits.items():
        checkpoint.write(relative, content)
    checkpoint.finish()


def tree(store):
    """Everything the checkpoints hold, so that a refusal can be seen to write nothing."""
    found = {}
    if store.directory.is_dir():
        for path in sorted(store.directory.rglob("*")):
            if path.is_file():
                found[str(path.relative_to(store.directory))] = path.read_bytes()
    return found


def files(root):
    return {path.name: path.read_bytes() for path in sorted(root.iterdir()) if path.is_file()}


def replay(initial, ops, skip):
    """The files as they are when only the requests outside ``skip`` were made."""
    state = {name: list(lines) for name, lines in initial.items()}
    for index, (name, kind, anchor, text) in enumerate(ops):
        if index in skip or anchor not in state[name]:
            continue
        place = state[name].index(anchor)
        if kind == "replace":
            state[name][place] = text
        elif kind == "insert":
            state[name].insert(place + 1, text)
        else:
            del state[name][place]
    return {
        name: "".join(f"{line}\n" for line in lines).encode("utf-8")
        for name, lines in state.items()
    }


def random_history(seed, requests=6):
    """Requests that each change a few lines; each one is recorded with its anchor and position."""
    rng = random.Random(seed)
    initial = {name: [f"{name}-{i}" for i in range(8)] for name in FILES}
    position = {line: float(i) for name in FILES for i, line in enumerate(initial[name])}
    current = {name: list(lines) for name, lines in initial.items()}
    ops = []
    for number in range(requests):
        for _ in range(rng.randint(1, 2)):
            name = rng.choice(FILES)
            if not current[name]:
                continue
            anchor = rng.choice(current[name])
            kind = rng.choice(["replace", "insert", "delete"])
            text = f"{anchor}+{number}"
            ops.append((name, kind, anchor, text if kind != "delete" else None, position[anchor]))
            place = current[name].index(anchor)
            if kind == "replace":
                current[name][place] = text
                position[text] = position[anchor]
            elif kind == "insert":
                current[name].insert(place + 1, text)
                position[text] = position[anchor] + 0.5
            else:
                del current[name][place]
    return initial, ops, position


def apply_history(store, root, initial, ops):
    """Make the requests in the real workspace, one checkpoint each."""
    for name in FILES:
        (root / name).write_bytes("".join(f"{line}\n" for line in initial[name]).encode("utf-8"))
    state = {name: list(lines) for name, lines in initial.items()}
    made = set()
    for number, (name, kind, anchor, text) in enumerate(ops):
        if anchor not in state[name]:
            continue
        made.add(number)
        place = state[name].index(anchor)
        if kind == "replace":
            state[name][place] = text
        elif kind == "insert":
            state[name].insert(place + 1, text)
        else:
            del state[name][place]
        request(
            store,
            f"request {number}",
            {name: "".join(f"{line}\n" for line in state[name]).encode("utf-8")},
        )
    return made


def ops_as_requests(ops):
    return [(name, kind, anchor, text) for name, kind, anchor, text, _ in ops]


@pytest.mark.parametrize("seed", range(40))
def test_random_histories_take_back_like_replay_without_it(tmp_path, seed):
    root, store = workspace(tmp_path)
    initial, ops, position = random_history(seed)
    made = apply_history(store, root, initial, ops_as_requests(ops))
    rng = random.Random(seed + 1000)
    taken = set()
    tried = set()
    # A take back over an overlap keeps the later change next to the removed one, which no replay
    # without it reproduces; the replay is compared only while there was no such overlap.
    exact = True
    for _ in range(2):
        remaining = [index for index in made if index not in tried]
        if not remaining:
            break
        chosen = rng.choice(remaining)
        later = [j for j in remaining if j > chosen]
        overlap = any(
            ops[j][0] == ops[chosen][0] and abs(position[ops[j][2]] - position[ops[chosen][2]]) < 2
            for j in later
        )
        requests = [
            name
            for name in (path.name for path in store._list())
            if not json.loads((store.directory / name / "manifest.json").read_text()).get(
                "takeback"
            )
        ]
        described = {
            json.loads((store.directory / name / "manifest.json").read_text())[
                "description"
            ]: number
            for number, name in enumerate(reversed(requests), start=1)
        }
        number = described[f"request {chosen}"]
        before = files(root)
        snapshot = tree(store)
        try:
            takeback.take_back(store, number)
        except takeback.Refused:
            assert files(root) == before, f"seed {seed}: a refusal must write nothing"
            assert tree(store) == snapshot, (
                f"seed {seed}: a refusal must leave the checkpoints alone"
            )
            assert overlap, f"seed {seed}: no overlap, but the take back was refused"
            tried.add(chosen)  # Not taken back, so it is still in the replay.
            continue
        taken.add(chosen)
        tried.add(chosen)
        exact = exact and not overlap
        if exact:
            expected = replay(initial, ops_as_requests(ops), taken)
            assert files(root) == expected, f"seed {seed}: {sorted(taken)}"
    while store._list():
        store.undo()
    original = {
        name: "".join(f"{line}\n" for line in initial[name]).encode("utf-8") for name in FILES
    }
    assert files(root) == original, f"seed {seed}"


def test_takes_back_one_request_and_keeps_the_later_ones(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\nfour\nfive\n")
    request(store, "first", {"a.txt": b"ONE\ntwo\nthree\nfour\nfive\n"})
    request(store, "second", {"a.txt": b"ONE\ntwo\nthree\nfour\nFIVE\n"})
    request(store, "third", {"a.txt": b"ONE\ntwo\nTHREE\nfour\nFIVE\n"})
    takeback.take_back(store, 2)
    assert (root / "a.txt").read_bytes() == b"ONE\ntwo\nTHREE\nfour\nfive\n"
    names = [row.description for row in takeback.overview(store)]
    assert names == ["third", "first"]  # The take back itself is a record, not a request.


def test_undo_of_the_takeback_brings_the_request_back(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\n")
    request(store, "first", {"a.txt": b"ONE\ntwo\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    takeback.take_back(store, 1)
    assert (root / "a.txt").read_bytes() == b"ONE\ntwo\n"
    store.undo()
    assert (root / "a.txt").read_bytes() == b"ONE\nTWO\n"
    store.undo()  # The request comes back into the list, and undo takes it back.
    assert (root / "a.txt").read_bytes() == b"ONE\ntwo\n"
    store.undo()
    assert (root / "a.txt").read_bytes() == b"one\ntwo\n"


def test_overlapping_change_refuses_and_names_the_request(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    request(store, "first", {"a.txt": b"one\nTWO\nthree\n"})
    request(store, "second", {"a.txt": b"one\nTWO!\nthree\n"})
    before = files(root)
    snapshot = tree(store)
    with pytest.raises(takeback.Refused) as caught:
        takeback.take_back(store, 2)
    message = str(caught.value)
    assert "a.txt" in message and "line 2" in message and "second" in message
    assert files(root) == before
    assert tree(store) == snapshot


def test_line_ends_are_kept(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\nfour\r\nfive\r\nsix")
    request(store, "first", {"a.txt": b"ONE\r\ntwo\r\nthree\r\nfour\r\nfive\r\nsix"})
    request(store, "second", {"a.txt": b"ONE\r\ntwo\r\nthree\r\nfour\r\nfive\r\nSIX"})
    request(store, "third", {"a.txt": b"ONE\r\nTWO\r\nthree\r\nfour\r\nfive\r\nSIX"})
    takeback.take_back(store, 2)
    assert (root / "a.txt").read_bytes() == b"ONE\r\nTWO\r\nthree\r\nfour\r\nfive\r\nsix"


def test_text_in_another_encoding_is_refused_when_merging(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes("ä\nb\nc\n".encode("latin-1"))
    request(store, "first", {"a.txt": "ä\nB\nc\n".encode("latin-1")})
    request(store, "second", {"a.txt": "ä\nB\nC\n".encode("latin-1")})
    with pytest.raises(takeback.Refused):
        takeback.take_back(store, 2)


def test_created_file_is_removed_when_nothing_changed_it_later(tmp_path):
    root, store = workspace(tmp_path)
    request(store, "make", {"new.txt": b"hello\n"})
    takeback.take_back(store, 1)
    assert not (root / "new.txt").exists()


def test_created_file_changed_later_is_refused(tmp_path):
    root, store = workspace(tmp_path)
    request(store, "make", {"new.txt": b"hello\n"})
    request(store, "edit", {"new.txt": b"hello\nworld\n"})
    with pytest.raises(takeback.Refused):
        takeback.take_back(store, 2)
    assert (root / "new.txt").read_bytes() == b"hello\nworld\n"


def test_deleted_file_comes_back_only_when_nothing_is_there(tmp_path):
    root, store = workspace(tmp_path)
    (root / "gone.txt").write_bytes(b"keep me\n")
    checkpoint = store.begin("delete")
    checkpoint.write("gone.txt", None)
    checkpoint.finish()
    takeback.take_back(store, 1)
    assert (root / "gone.txt").read_bytes() == b"keep me\n"


def test_hand_edit_after_the_request_is_refused_and_kept(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\n")
    request(store, "first", {"a.txt": b"ONE\n"})
    (root / "a.txt").write_bytes(b"ONE\nmine\n")
    with pytest.raises(takeback.Refused):
        takeback.take_back(store, 1)
    assert (root / "a.txt").read_bytes() == b"ONE\nmine\n"


def test_hand_edit_after_the_last_request_is_refused(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"a\nb\nc\nd\ne\nf\n")
    request(store, "first", {"a.txt": b"A\nb\nc\nd\ne\nf\n"})
    request(store, "second", {"a.txt": b"A\nb\nc\nd\ne\nF\n"})
    (root / "a.txt").write_bytes(b"A\nb\nc\nd\ne\nF\nmine\n")
    with pytest.raises(takeback.Refused):
        takeback.take_back(
            store, 2
        )  # The file changed by hand after the last request: unknown base.
    assert (root / "a.txt").read_bytes() == b"A\nb\nc\nd\ne\nF\nmine\n"


@pytest.mark.skipif(not POSIX, reason="Unix file modes")
def test_executable_bit_comes_back(tmp_path):
    root, store = workspace(tmp_path)
    script = root / "run.sh"
    script.write_bytes(b"echo one\n")
    script.chmod(0o644)
    checkpoint = store.begin("change")
    checkpoint.write("run.sh", b"echo two\n", 0o755)
    checkpoint.finish()
    takeback.take_back(store, 1)
    assert script.read_bytes() == b"echo one\n"
    assert script.stat().st_mode & 0o777 == 0o644


def test_stopped_between_two_files_puts_everything_back(tmp_path, monkeypatch):
    root, store = workspace(tmp_path)
    (root / "f0.txt").write_bytes(b"a\n")
    (root / "f1.txt").write_bytes(b"b\n")
    request(store, "first", {"f0.txt": b"A\n", "f1.txt": b"B\n"})
    request(store, "second", {"f0.txt": b"A!\n", "f1.txt": b"B!\n"})
    before = files(root)
    snapshot = tree(store)
    calls = []
    from anka.execution import checkpoint as module

    real_put = module.RollingCheckpoint._put

    def failing(self, path, content, mode):
        calls.append(path.name)
        if len(calls) == 2:
            raise OSError("disk full")
        return real_put(self, path, content, mode)

    monkeypatch.setattr(module.RollingCheckpoint, "_put", failing)
    with pytest.raises(takeback.Refused):
        takeback.take_back(store, 2)
    assert files(root) == before
    assert tree(store) == snapshot


def test_stopped_while_later_requests_are_moved_puts_everything_back(tmp_path, monkeypatch):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    request(store, "first", {"a.txt": b"ONE\ntwo\nthree\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\nthree\n"})
    request(store, "third", {"a.txt": b"ONE\nTWO\nTHREE\n"})
    before = files(root)
    snapshot = tree(store)
    real = takeback.atomic_write

    def failing(target, data):
        # The later requests' manifests are written after their blobs; the first one fails.
        if target.name == "manifest.json" and target.parent.parent == store.directory:
            raise OSError("disk full")
        return real(target, data)

    monkeypatch.setattr(takeback, "atomic_write", failing)
    with pytest.raises(takeback.Refused):
        takeback.take_back(store, 2)
    monkeypatch.setattr(takeback, "atomic_write", real)
    assert files(root) == before
    assert tree(store) == snapshot


def test_overview_says_which_requests_come_out_cleanly(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\n")
    request(store, "first", {"a.txt": b"ONE\ntwo\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    request(store, "third", {"a.txt": b"ONE\nTWO!\n"})
    rows = takeback.overview(store)
    assert [row.number for row in rows] == [1, 2, 3]
    assert [row.clean for row in rows] == [True, False, True]
    assert rows[2].files == ["a.txt"]


def test_describe_shows_removed_and_changed_files(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\n")
    request(store, "first", {"a.txt": b"ONE\n", "b.txt": b"new\n"})
    current = takeback.plan(store, 1)
    lines = takeback.describe(current)
    assert any("a.txt" in line for line in lines)
    assert any("-ONE" in line or "+one" in line for line in lines)


def test_a_failed_put_back_keeps_the_request_in_its_folder(tmp_path, monkeypatch):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\n")
    request(store, "first", {"a.txt": b"ONE\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    real = takeback._move_later

    def failing(groups):
        raise OSError("disk full")

    def failing_restore(folder, base):
        raise OSError("disk full")

    monkeypatch.setattr(takeback, "_move_later", failing)
    monkeypatch.setattr(takeback, "restore_taken", failing_restore)
    with pytest.raises(takeback.Refused) as caught:
        takeback.take_back(store, 2)
    monkeypatch.setattr(takeback, "_move_later", real)
    assert "kept in" in str(caught.value)
    kept = [
        path
        for path in store.directory.rglob("manifest.json")
        if json.loads(path.read_text(encoding="utf-8")).get("description") == "second"
    ]
    assert kept, "the request must not be deleted when it could not be put back"


@pytest.fixture
def shell(tmp_path, monkeypatch):
    """A console in a project of its own, with the commands as they are."""
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    monkeypatch.setattr(
        shell_module,
        "make_console",
        lambda _file: Console(file=StringIO(), width=120, color_system=None),
    )
    original = TerminalComposer.__init__

    def without_terminal(self, *args, **kwargs):
        with create_pipe_input() as pipe:
            original(self, *args, prompt_input=pipe, prompt_output=DummyOutput(), **kwargs)

    monkeypatch.setattr(TerminalComposer, "__init__", without_terminal)
    console = AnkaInteractiveShell()
    console.state.mode = "ask"
    console.model_override = MODEL
    console.answer = ""

    async def choose(title, options, selected=None, **_named):
        return console.answer

    monkeypatch.setattr(console.screen, "choose_async", choose)
    return console


def run_console(shell, text):
    """What the console prints for one line typed at it."""
    shell.console.file.seek(0)
    shell.console.file.truncate()
    asyncio.run(shell.handle(text))
    return shell.console.file.getvalue()


def test_console_takes_back_the_number_it_is_given(shell):
    root = shell.root_path
    store = CheckpointStore(root)
    request(store, "first", {"a.txt": b"ONE\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    shell.answer = "yes"
    run_console(shell, "/undo 2")
    assert (root / "a.txt").read_bytes() == b"one\nTWO\n"


def test_console_writes_nothing_unless_it_is_agreed(shell):
    root = shell.root_path
    store = CheckpointStore(root)
    request(store, "first", {"a.txt": b"ONE\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    shell.answer = ""
    before = files(root)
    run_console(shell, "/undo 2")
    assert files(root) == before


def test_console_lists_what_can_be_taken_back(shell):
    store = CheckpointStore(shell.root_path)
    request(store, "first", {"a.txt": b"ONE\n"})
    request(store, "second", {"a.txt": b"ONE\nTWO\n"})
    printed = run_console(shell, "/undo list")
    assert "second" in printed and "first" in printed and "a.txt" in printed


class Ended(BaseException):
    """Stands for a process that is killed: nothing after it runs, not even the repair."""


def three_requests(tmp_path):
    root, store = workspace(tmp_path)
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("one\ntwo\nthree\nfour\n", encoding="utf-8")
    request(
        store, "first", {"a.txt": b"ONE\ntwo\nthree\nfour\n", "b.txt": b"ONE\ntwo\nthree\nfour\n"}
    )
    request(store, "second", {"a.txt": b"ONE\ntwo\nTHREE\nfour\n"})
    request(store, "third", {"b.txt": b"ONE\ntwo\nthree\nFOUR\n"})
    return root, store


def test_ended_at_any_point_undo_brings_everything_back(tmp_path, monkeypatch):
    reached = 0
    for stop in range(1, 60):
        (tmp_path / str(stop)).mkdir()
        root, store = three_requests(tmp_path / str(stop))
        before, kept = files(root), [path.name for path in store._list()]
        count = 0

        def counted(real, stop=stop):
            def run(*args, **kwargs):
                nonlocal count
                count += 1
                if count == stop:
                    raise Ended
                return real(*args, **kwargs)

            return run

        with monkeypatch.context() as patch:
            for name in ("atomic_write", "copy_file"):
                patch.setattr(takeback, name, counted(getattr(takeback, name)))
            patch.setattr(takeback.os, "replace", counted(os.replace))

            def gone(*_args):
                raise Ended

            patch.setattr(takeback, "restore_taken", gone)
            try:
                takeback.take_back(store, 3)
            except Ended:
                pass
            else:
                break
        reached = stop
        again = CheckpointStore(root, tmp_path / str(stop) / "state")
        if [path.name for path in again._list()] != kept:
            again.undo()
        assert files(root) == before
        assert [path.name for path in again._list()] == kept
        for _ in kept:  # The requests can still be undone, one after the other.
            again.undo()
        assert files(root)["a.txt"] == b"one\ntwo\nthree\nfour\n"
    assert reached > 8


def test_going_back_past_a_take_back_leaves_undo_usable(tmp_path):
    root, store = three_requests(tmp_path)
    ids = [path.name for path in store._list()]
    takeback.take_back(store, 2)
    store.undo_all([ids[2]])
    assert files(root)["b.txt"] == b"ONE\ntwo\nthree\nfour\n"
    while store._list():
        store.undo()
    assert files(root)["b.txt"] == b"one\ntwo\nthree\nfour\n"


def test_a_part_of_a_take_back_is_not_taken_back_alone(tmp_path):
    root, store = three_requests(tmp_path)
    takeback.take_back(store, 2)
    before = files(root)
    with pytest.raises(RuntimeError, match="comes back whole"):
        store.take_back("a.txt")
    assert files(root) == before


def test_what_was_there_before_a_request_is_known_after_a_take_back(tmp_path):
    root, store = three_requests(tmp_path)
    ids = [path.name for path in store._list()]
    takeback.take_back(store, 3)
    found, since, _earlier = store.before_from(ids[1])
    assert since == []
    assert found["a.txt"][0] == b"one\ntwo\nthree\nfour\n"


def test_a_take_back_is_known_to_why_and_redo_has_nothing_to_bring(tmp_path):
    from anka.execution import why
    from anka.execution.redo import Redo

    root, store = workspace(tmp_path)
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    checkpoint = store.begin("write a long enough line")
    checkpoint.write("a.txt", b"one\na line that is long enough\n")
    checkpoint.finish()
    why.remember(
        root,
        checkpoint,
        session="s",
        turn="t",
        request="write a long enough line",
        model="m",
        proof={},
        choices=[],
    )

    def written():
        return [record["checkpoint"] for record in why._load(root)]

    redo = Redo(store)
    redo.undo()
    assert written() == []
    redo.redo()
    assert written() == [checkpoint.id]
    takeback.take_back(store, 1)
    assert written() == []
    redo.undo()
    assert written() == [checkpoint.id]
    assert files(root)["a.txt"] == b"one\na line that is long enough\n"
    with pytest.raises(RuntimeError, match="nothing to redo"):
        redo.redo()


def test_requests_keep_their_order_while_the_clock_stands_still(tmp_path, monkeypatch):
    root, store = workspace(tmp_path)
    monkeypatch.setattr("anka.execution.checkpoint.time.time_ns", lambda: 1_000)
    for number in range(12):
        request(store, f"request {number}", {"a.txt": f"{number}\n".encode()})
    for number in reversed(range(1, 12)):
        store.undo()
        assert (root / "a.txt").read_bytes() == f"{number - 1}\n".encode()


def test_a_clash_is_a_typed_refusal_that_names_the_later_request(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    request(store, "first", {"a.txt": b"one\nTWO\nthree\n"})
    request(store, "second", {"a.txt": b"one\nTWO!\nthree\n"})
    with pytest.raises(takeback.Clash) as caught:
        takeback.plan(store, 2)
    assert caught.value.path == "a.txt" and caught.value.line == 2
    assert caught.value.number == 1  # The later request, 1 being the latest.
    assert "second" in caught.value.request


def test_undo_of_a_clash_offers_the_ways_and_writes_nothing(tmp_path, monkeypatch):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    request(store, "first", {"a.txt": b"one\nTWO\nthree\n"})
    request(store, "second", {"a.txt": b"one\nTWO!\nthree\n"})
    before = files(root)
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = type("Agent", (), {"checkpoints": store})()
    shown, asked, ran = [], [], []
    shell.console = type(
        "Console", (), {"print": lambda self, line, **_: shown.append(str(line))}
    )()

    async def choose(question, options):
        asked.append([option.value for option in options])
        return "agent"

    shell.screen = type("Screen", (), {"choose_async": staticmethod(choose)})()

    async def run_agent(text, *args, **kwargs):
        ran.append(text)

    shell._run_agent = run_agent
    asyncio.run(shell._take_back("2"))
    assert files(root) == before
    assert asked == [["", "rewind", "agent"]]
    assert "Request 2" in " ".join(shown) and "line 2" in " ".join(shown)
    assert ran and "a.txt" in ran[0]
    assert "-two" in ran[0] and "+TWO" in ran[0]  # The model is told what is to go.


def test_going_back_at_a_clash_goes_to_that_very_request(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\n")
    request(store, "first", {"a.txt": b"one\nTWO\n"})
    request(store, "second", {"a.txt": b"one\nTWO!\n"})
    names = sorted(path.name for path in store.directory.iterdir() if path.is_dir())
    points = [SimpleNamespace(checkpoint_id=name) for name in names]
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = SimpleNamespace(checkpoints=store, rewind_points=lambda: points)
    shell.console = SimpleNamespace(print=lambda *_, **__: None)
    went = []

    async def choose(question, options):
        return "rewind"

    async def rewind_to(found, index):
        went.append(index)

    shell.screen = SimpleNamespace(choose_async=choose)
    shell._rewind_to = rewind_to
    asyncio.run(shell._take_back("2"))
    assert went == [0]


def test_choosing_no_at_a_clash_says_nothing_was_done(tmp_path):
    root, store = workspace(tmp_path)
    (root / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    request(store, "first", {"a.txt": b"one\nTWO\nthree\n"})
    request(store, "second", {"a.txt": b"one\nTWO!\nthree\n"})
    shown = []
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = type("Agent", (), {"checkpoints": store})()
    shell.console = type(
        "Console", (), {"print": lambda self, line, **_: shown.append(str(line))}
    )()

    async def choose(question, options):
        return ""

    shell.screen = type("Screen", (), {"choose_async": staticmethod(choose)})()
    asyncio.run(shell._take_back("2"))
    assert any("Nothing was done." in line for line in shown)
    assert (root / "a.txt").read_bytes() == b"one\nTWO!\nthree\n"
