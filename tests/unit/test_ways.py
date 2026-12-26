# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Another way: a copy from before a request has the files of that moment, and keeping it is safe."""

import os
import subprocess
from pathlib import Path

import pytest

from anka.agent import engine
from anka.agent.engine import Agent, RewindPoint
from anka.cli import ways, worktree
from anka.cli.worktree import WorktreeError
from anka.conversation.session import SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import ScriptedGateway

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@localhost",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@localhost",
    "GIT_CONFIG_NOSYSTEM": "1",
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Worktrees, checkpoints and conversations go to the test's own folders, never the user's."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ways, "STALE_SECONDS", 600.0)


def git(folder, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ENV)
    done = subprocess.run(["git", *args], cwd=str(folder), env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def repo(tmp_path):
    """A project with a commit: a text file, an executable, a binary, a file to delete and one to rename."""
    project = tmp_path / "project x"
    project.mkdir()
    git(project, "init", "-q")
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    (project / "b.txt").write_text("b\n", encoding="utf-8")
    (project / "run.sh").write_text("echo base\n", encoding="utf-8")
    (project / "run.sh").chmod(0o755)
    (project / "data.bin").write_bytes(bytes(range(256)))
    (project / "to-delete.txt").write_text("gone\n", encoding="utf-8")
    (project / "rename-from.txt").write_text("moved\n", encoding="utf-8")
    (project / ".gitignore").write_text("*.log\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "base")
    return project


def request(project, edits, description="request"):
    """One request as the agent makes it: a checkpoint that records each change, then finished."""
    store = CheckpointStore(project)
    checkpoint = store.begin(description)
    for relative, content, *mode in edits:
        checkpoint.write(relative, content, mode[0] if mode else 0o644)
    checkpoint.finish()
    return checkpoint.id


def tree(project):
    """Every file Git does not ignore, with its content and whether it is executable."""
    found = {}
    listed = git(project, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split(
        "\0"
    )
    for relative in listed:
        path = project / relative
        if relative and path.is_file():
            found[relative] = (
                path.read_bytes(),
                bool(path.stat().st_mode & 0o111) and os.name != "nt",
            )
    return found


def test_the_state_before_each_request_is_rebuilt_from_the_checkpoints(tmp_path):
    project = repo(tmp_path)
    (project / "a.txt").write_text(
        "by hand before\n", encoding="utf-8"
    )  # Uncommitted work of the user.
    before_one = tree(project)
    one = request(project, [("a.txt", b"one\n"), ("new.txt", b"new\n"), ("to-delete.txt", None)])
    before_two = tree(project)
    two = request(
        project,
        [
            ("b.txt", bytes(range(10))),
            ("run.sh", b"echo changed\n", 0o755),
            ("rename-from.txt", None),
            ("renamed.txt", b"moved\n"),
            ("crlf.txt", b"x\r\ny\r\n"),
        ],
    )
    before_three = tree(project)
    three = request(project, [("a.txt", b"three\n"), ("sub dir/ı şğ.txt", "ü\n".encode("utf-8"))])
    assert tree(project) != before_three

    for checkpoint, expected in [(one, before_one), (two, before_two), (three, before_three)]:
        state, unknown = ways.start_state(project, checkpoint)
        assert unknown == []
        assert at_request(project, checkpoint) == expected
    assert tree(project) != before_one  # The main folder keeps its present state.


def test_a_change_by_hand_is_named_and_kept_as_it_is(tmp_path):
    project = repo(tmp_path)
    one = request(project, [("a.txt", b"one\n")])
    (project / "a.txt").write_text("by hand\n", encoding="utf-8")
    state, unknown = ways.start_state(project, one)
    assert unknown == ["a.txt"]
    assert state["a.txt"][0] == b"by hand\n"


def test_checkpoints_that_are_gone_refuse_instead_of_guessing(tmp_path):
    project = repo(tmp_path)
    one = request(project, [("a.txt", b"one\n")])
    forgotten = CheckpointStore(project).directory / "forgotten"
    forgotten.parent.mkdir(parents=True, exist_ok=True)
    forgotten.write_text(one + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="cannot go back"):
        ways.start_state(project, one)


def make_copy(project, checkpoint, new_content=None):
    state, unknown = ways.start_state(project, checkpoint)
    way = ways.make(project, checkpoint, state)
    if new_content is not None:
        for relative, data in new_content.items():
            (way.path / relative).write_bytes(data)
    return way, unknown


def test_the_copy_holds_the_files_of_that_request_and_the_main_folder_does_not_change(tmp_path):
    project = repo(tmp_path)
    request(project, [("a.txt", b"one\n"), ("to-delete.txt", None)])
    two = request(project, [("b.txt", b"two\n"), ("new.txt", b"x\n")])
    request(project, [("a.txt", b"three\n")])
    main_before = tree(project)
    head_before = git(project, "rev-parse", "HEAD")

    way, unknown = make_copy(project, two)

    assert unknown == []
    assert plain_ends(tree(way.path)) == plain_ends(at_request(project, two))
    assert tree(project) == main_before
    assert git(project, "rev-parse", "HEAD") == head_before
    assert way.record["status"] == ways.BUILDING


def plain_ends(files):
    """The same files without what Git for Windows does to the ends of lines in a checkout."""
    return {name: (data.replace(b"\r\n", b"\n"), run) for name, (data, run) in files.items()}


def commit_tree(project):
    """The plain files of the last commit, with content and whether executable."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ENV)
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "-z", "HEAD"], cwd=str(project), env=env, capture_output=True
    ).stdout
    found = {}
    for item in listed.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, sha = meta.split()
        if kind != b"blob" or mode == b"120000":
            continue
        data = subprocess.run(
            ["git", "cat-file", "blob", sha.decode()],
            cwd=str(project),
            env=env,
            capture_output=True,
        ).stdout
        found[path.decode()] = (data, mode == b"100755")
    return found


def at_request(project, checkpoint):
    """The whole project as the request had it: the commit, with the state of the request laid over."""
    files = commit_tree(project)
    state, _unknown = ways.start_state(project, checkpoint)
    for relative, item in state.items():
        if item is None:
            files.pop(relative, None)
        else:
            data, mode = item
            files[relative] = (data, bool(mode & 0o111))
    return files


def test_the_copy_is_a_worktree_of_the_last_commit_with_its_own_branch(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    assert git(way.path, "rev-parse", "HEAD") == git(project, "rev-parse", "HEAD")
    assert git(way.path, "rev-parse", "--abbrev-ref", "HEAD").strip() == f"anka/{way.name}"
    assert way.path.name == way.name and way.path.parent == worktree._home(project)


def start_agent(project, tmp_path):
    sessions = SessionManager(tmp_path / "sessions")
    agent = Agent(ScriptedGateway(), project, session_manager=sessions)
    agent.messages = [
        AnkaMessage(MessageRole.USER, "first"),
        AnkaMessage(MessageRole.ASSISTANT, "ok"),
    ]
    return agent


def test_a_copy_has_the_conversation_before_the_request_and_its_own_session(tmp_path):
    project = repo(tmp_path)
    agent = start_agent(project, tmp_path)
    agent.sessions.get_or_create_session()
    checkpoint = request(project, [("a.txt", b"one\n")])
    agent.messages.append(AnkaMessage(MessageRole.USER, "second"))
    agent.points = [RewindPoint("second", 2, 0, checkpoint)]
    state, _unknown = ways.start_state(project, checkpoint)
    way = ways.finish(ways.make(project, checkpoint, state), agent, 0, "second")

    copy = agent.sessions.get_or_create_session(way.record["session"])
    assert way.record["status"] == ways.READY
    assert len(copy.messages) == 2  # Before the request: "first" and its answer, not "second".
    assert copy.workspace == str(way.path)
    assert len(agent.messages) == 3  # The original conversation is as it is.


def test_a_copy_that_is_ready_is_recognized_from_its_folder(tmp_path):
    project = repo(tmp_path)
    agent = start_agent(project, tmp_path)
    agent.sessions.get_or_create_session()
    checkpoint = request(project, [("a.txt", b"one\n")])
    agent.points = [RewindPoint("second", 2, 0, checkpoint)]
    state, _unknown = ways.start_state(project, checkpoint)
    way = ways.finish(ways.make(project, checkpoint, state), agent, 0, "second")
    assert ways.way_of(way.path).name == way.name
    assert ways.way_of(project) is None
    assert ways.latest(project, agent.sessions.get_or_create_session().session_id).name == way.name


def test_a_copy_is_not_made_when_the_folder_is_not_git(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    assert not ways.is_git(folder)
    with pytest.raises(WorktreeError):
        ways.make(folder, "1-ab", {})


def test_keeping_the_second_way_replaces_the_first_and_undo_takes_it_back(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n"), ("b.txt", b"first two\n")])
    request(project, [("a.txt", b"first three\n"), ("new.txt", b"first\n")])
    (project / "notes.txt").write_text("work of the user\n", encoding="utf-8")
    way, _unknown = make_copy(project, two)
    (way.path / "a.txt").write_bytes(b"second way\n")
    (way.path / "copy-only.txt").write_bytes(b"made by the second way\n")
    way = _as_ready(way)

    keep = ways.plan_keep(way)
    assert keep.conflicts == []
    written = ways.apply_keep(way, keep)
    assert sorted(written) == ["a.txt", "b.txt", "copy-only.txt", "new.txt"]
    now = tree(project)
    assert now["a.txt"][0] == b"second way\n"
    assert now["b.txt"][0] == b"b\n"  # Not changed by the second way: back to before the request.
    assert "new.txt" not in now
    assert now["notes.txt"][0] == b"work of the user\n"  # Not part of the first way: kept.
    CheckpointStore(project).undo()
    assert tree(project)["a.txt"][0] == b"first three\n"
    assert tree(project)["new.txt"][0] == b"first\n"


def _as_ready(way):
    way.record.update(status=ways.READY, origin="origin", session="session-none", point_turns=0)
    ways._write_record(way.path, way.record)
    return ways.Way(way.name, way.path, way.main, way.record)


def test_a_change_by_hand_since_the_request_stops_the_keep_and_writes_nothing(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    request(project, [("a.txt", b"first three\n")])
    (project / "a.txt").write_text("the user's own change\n", encoding="utf-8")
    way, _unknown = make_copy(project, two)
    (way.path / "a.txt").write_bytes(b"second way\n")
    way = _as_ready(way)
    keep = ways.plan_keep(way)
    assert keep.conflicts == ["a.txt"]
    with pytest.raises(WorktreeError, match="nothing was brought in"):
        ways.apply_keep(way, keep)
    assert tree(project)["a.txt"][0] == b"the user's own change\n"


def test_a_file_the_copy_changed_must_still_hold_what_the_copy_started_from(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (project / "b.txt").write_text("edited by hand after the request\n", encoding="utf-8")
    (way.path / "b.txt").write_bytes(b"second way\n")
    way = _as_ready(way)
    keep = ways.plan_keep(way)
    assert keep.conflicts == ["b.txt"]
    assert (project / "b.txt").read_text(encoding="utf-8") == "edited by hand after the request\n"


def test_the_approval_shows_the_change_of_each_file(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\ntwo\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "a.txt").write_bytes(b"one\nthree\n")
    way = _as_ready(way)
    keep = ways.plan_keep(way)
    text = "\n".join(ways.show(keep))
    assert "a.txt: +1 -1" in text and "-two" in text and "+three" in text


def test_a_binary_file_in_the_approval_is_named_not_shown(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("data.bin", b"\xff\xfe\x00")])
    way, _unknown = make_copy(project, two)
    (way.path / "data.bin").write_bytes(b"\x00\x01")
    way = _as_ready(way)
    keep = ways.plan_keep(way)
    assert any("data.bin" in line and "not text" in line for line in ways.show(keep))


def test_the_comparison_table_names_both_ways_and_gives_no_verdict(tmp_path):
    side = ways.Side(
        files=["a.txt"],
        added=1,
        removed=0,
        tests="passed",
        cost=0.0,
        requests=0,
        choices=[],
        request="first request",
        seconds=0.0,
    )
    other = ways.Side(
        files=["a.txt"],
        added=2,
        removed=1,
        tests="failed",
        cost=0.0,
        requests=1,
        choices=["Chose x"],
        request="second",
        seconds=3.0,
    )
    text = "\n".join(ways.describe("way-x", side, other))
    assert "First way" in text and "Second way: way-x" in text
    assert "failed" in text and "passed" in text
    assert "+2 -1" in text and "Chose x" in text
    assert "best" not in text.lower() and "winner" not in text.lower()


def test_a_process_killed_while_it_makes_a_copy_leaves_nothing_behind(tmp_path):
    project = repo(tmp_path)
    (project / "own.txt").write_bytes(b"not committed yet\n")  # So the copy has changes in it.
    two = request(project, [("a.txt", b"one\n")])
    script = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from anka.cli import ways\n"
        "real = ways._write_tree\n"
        "def killed(path, state):\n"
        "    real(path, state)\n"
        "    os._exit(9)\n"
        "ways._write_tree = killed\n"
        "state, _ = ways.start_state(Path(sys.argv[1]), sys.argv[2])\n"
        "ways.make(Path(sys.argv[1]), sys.argv[2], state)\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    done = subprocess.run(
        [os.sys.executable, "-c", script, str(project), two],
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 9, done.stderr
    copies = [name for name, *_ in worktree.listing(project) if name.startswith(ways.PREFIX)]
    assert len(copies) == 1  # Left by the killed process; too new to be taken as abandoned.
    ways.STALE_SECONDS = 0.0
    ways.clear_abandoned(project)
    assert [name for name, *_ in worktree.listing(project) if name.startswith(ways.PREFIX)] == []
    assert "anka/" not in git(project, "branch", "--list")
    assert not list(worktree._home(project).glob("*" + ways.RECORD))


def test_a_copy_that_fails_while_it_is_made_is_taken_away_again(tmp_path):
    project = repo(tmp_path)
    (project / "own.txt").write_bytes(b"not committed yet\n")  # So the copy has changes in it.
    two = request(project, [("a.txt", b"one\n")])
    state, _unknown = ways.start_state(project, two)
    real = ways._write_tree

    def dies(path, state):
        real(path, state)
        raise KeyboardInterrupt

    ways._write_tree = dies
    try:
        with pytest.raises(KeyboardInterrupt):
            ways.make(project, two, state)
    finally:
        ways._write_tree = real
    names = [name for name, *_ in worktree.listing(project) if name.startswith(ways.PREFIX)]
    assert names == []  # make() undoes its own half copy when it can.


def test_a_copy_from_a_request_before_a_summary_keeps_the_summaries_before_it(tmp_path):
    project = repo(tmp_path)
    agent = start_agent(project, tmp_path)
    agent.sessions.get_or_create_session()
    old = request(project, [("a.txt", b"one\n")])
    new = request(project, [("a.txt", b"two\n")])
    before_summary = [
        AnkaMessage(MessageRole.USER, "old one"),
        AnkaMessage(MessageRole.ASSISTANT, "ok"),
        AnkaMessage(MessageRole.USER, "old two"),
    ]
    agent.compactions = [engine.Compaction(before_summary, [RewindPoint("old two", 2, 0, old)])]
    agent.messages = [
        AnkaMessage(MessageRole.USER, "[summary]"),
        AnkaMessage(MessageRole.USER, "two"),
    ]
    agent.points = [RewindPoint("two", 1, 0, new)]

    way = ways.finish(
        ways.make(project, old, ways.start_state(project, old)[0]), agent, 0, "old two"
    )
    copy = agent.sessions.get_or_create_session(way.record["session"])
    assert [item["content"] for item in copy.messages] == ["old one", "ok"]
    assert agent.sessions.load_compactions(copy.session_id) == []

    second = ways.finish(
        ways.make(project, new, ways.start_state(project, new)[0]), agent, 1, "two"
    )
    copy = agent.sessions.get_or_create_session(second.record["session"])
    assert [item["content"] for item in copy.messages] == ["[summary]"]
    assert len(agent.sessions.load_compactions(copy.session_id)) == 1


def test_the_comparison_counts_each_way_and_runs_the_same_check_on_both(tmp_path):
    project = repo(tmp_path)
    agent = start_agent(project, tmp_path)
    agent.sessions.get_or_create_session()
    checkpoint = request(project, [("a.txt", b"one\n")])
    request(project, [("a.txt", b"first way\n")])
    agent.points = [RewindPoint("first", 2, 0, checkpoint)]
    way = ways.finish(
        ways.make(project, checkpoint, ways.start_state(project, checkpoint)[0]), agent, 0, "first"
    )
    (way.path / "a.txt").write_bytes(b"second way\nmore\n")
    checked = []

    def check(folder):
        checked.append(folder)
        return "passed" if folder == project else "failed"

    first, second = ways.compare(way, check)
    assert first.files == ["a.txt"] and (first.added, first.removed) == (1, 1)
    assert second.files == ["a.txt"] and (second.added, second.removed) == (2, 1)
    assert (first.tests, second.tests) == ("passed", "failed")
    assert sorted(checked, key=str) == sorted([project, way.path], key=str)
    assert second.requests == 0 and first.requests == 0


def test_a_worktree_of_the_users_own_named_like_a_copy_is_never_taken_away(tmp_path, monkeypatch):
    project = repo(tmp_path)
    own = worktree.start(
        project, "way-foo"
    )  # Made with `anka -w way-foo`, with no record of Anka's.
    (own.path / "b.txt").write_text("the user's own work\n", encoding="utf-8")  # Not yet committed.
    git(
        own.path,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=t@localhost",
        "commit",
        "-q",
        "-am",
        "own",
    )
    (own.path / "b.txt").write_text("unsaved\n", encoding="utf-8")
    monkeypatch.setattr(ways, "STALE_SECONDS", 0.0)
    two = request(project, [("a.txt", b"one\n")])
    ways.make(project, two, ways.start_state(project, two)[0])  # Sweeps old copies first.
    assert (own.path / "b.txt").read_text(encoding="utf-8") == "unsaved\n"
    assert "anka/way-foo" in git(project, "branch", "--list")
    assert own.path.is_dir()


def test_a_clean_worktree_of_the_user_named_way_is_not_taken_away_either(tmp_path, monkeypatch):
    project = repo(tmp_path)
    own = worktree.start(project, "way-bar")
    monkeypatch.setattr(ways, "STALE_SECONDS", 0.0)
    two = request(project, [("a.txt", b"one\n")])
    ways.make(project, two, ways.start_state(project, two)[0])
    assert own.path.is_dir() and "anka/way-bar" in git(project, "branch", "--list")


def test_an_old_hand_edit_of_a_file_neither_way_touched_does_not_block_keep(tmp_path):
    project = repo(tmp_path)
    request(project, [("a.txt", b"one\n")])  # Anka changed a.txt long ago.
    (project / "a.txt").write_text("edited by hand, long after\n", encoding="utf-8")
    two = request(project, [("b.txt", b"two\n")])  # The request the copy starts before.
    way, unknown = make_copy(project, two)
    assert unknown == ["a.txt"]  # Named when the copy is made, as it cannot be told apart.
    (way.path / "b.txt").write_bytes(b"second way\n")
    way = _as_ready(way)
    keep = ways.plan_keep(way)
    assert keep.conflicts == []
    assert [item[0] for item in keep.writes] == ["b.txt"]


def test_a_break_between_two_checkpoints_before_the_request_is_not_reported(tmp_path):
    project = repo(tmp_path)
    request(project, [("a.txt", b"one\n")])
    (project / "a.txt").write_text("by hand\n", encoding="utf-8")
    request(project, [("a.txt", b"two\n")])  # Overwrites the hand edit: nothing is left of it.
    three = request(project, [("b.txt", b"three\n")])
    assert ways.start_state(project, three)[1] == []


def test_a_second_keep_brings_only_what_the_copy_changed_after_the_first(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "a.txt").write_bytes(b"second way\n")
    way = _as_ready(way)
    ways.apply_keep(way, ways.plan_keep(way))
    assert (project / "a.txt").read_bytes() == b"second way\n"

    (way.path / "b.txt").write_bytes(b"round two\n")  # Only this, after the first keep.
    keep = ways.plan_keep(way)
    assert keep.conflicts == []
    assert [item[0] for item in keep.writes] == ["b.txt"]  # a.txt keeps what the first keep wrote.
    ways.apply_keep(way, keep)
    assert (project / "a.txt").read_bytes() == b"second way\n"
    assert (project / "b.txt").read_bytes() == b"round two\n"


def test_after_a_keep_the_comparison_starts_from_the_kept_result(tmp_path):
    project = repo(tmp_path)
    agent = start_agent(project, tmp_path)
    agent.sessions.get_or_create_session()
    checkpoint = request(project, [("a.txt", b"one\n")])
    agent.points = [RewindPoint("first", 2, 0, checkpoint)]
    way = ways.finish(
        ways.make(project, checkpoint, ways.start_state(project, checkpoint)[0]), agent, 0, "first"
    )
    (way.path / "a.txt").write_bytes(b"second way\n")
    ways.apply_keep(way, ways.plan_keep(way))
    way = ways.way_of(way.path)
    first, second = ways.compare(way, lambda folder: "not run")
    assert (
        first.files == [] and second.files == []
    )  # The kept file is the copy's, not the first way's.
    assert way.record["kept"]


@pytest.mark.skipif(os.name == "nt", reason="Git for Windows checks a link out as a plain file")
def test_a_tracked_link_that_the_main_folder_also_has_stays_a_link_in_the_copy(tmp_path):
    project = repo(tmp_path)
    (project / "link.txt").symlink_to("a.txt")
    git(project, "add", "link.txt")
    git(project, "commit", "-q", "-m", "link")
    two = request(project, [("b.txt", b"two\n")])
    way, _unknown = make_copy(project, two)
    assert (way.path / "link.txt").is_symlink()
    assert os.readlink(way.path / "link.txt") == "a.txt"
    assert (project / "link.txt").is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="the executable bit is not kept on Windows")
def test_a_change_of_the_executable_bit_alone_is_a_change_of_the_copy(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("b.txt", b"two\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "run.sh").chmod(0o644)
    way = _as_ready(way)
    assert "run.sh" in ways.copy_changes(way)
    assert "run.sh" in [item[0] for item in ways.plan_keep(way).writes]


@pytest.mark.skipif(os.name == "nt", reason="the executable bit is not kept on Windows")
def test_keeping_a_change_of_the_executable_bit_is_undone_with_it(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("b.txt", b"two\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "run.sh").chmod(0o644)
    way = _as_ready(way)
    ways.apply_keep(way, ways.plan_keep(way))
    assert not (project / "run.sh").stat().st_mode & 0o111
    CheckpointStore(project).undo()
    assert (project / "run.sh").stat().st_mode & 0o777 == 0o755


def test_the_state_of_a_request_holds_only_the_files_that_differ_from_the_last_commit(tmp_path):
    project = repo(tmp_path)
    one = request(project, [("a.txt", b"one\n")])
    delta, unknown = ways.start_state(project, one)
    assert set(delta) == {"a.txt"} and unknown == []  # The other files are as the commit has them.


def test_a_file_committed_in_the_main_folder_after_the_copy_is_a_conflict_too(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (project / "b.txt").write_text("the user's, and committed\n", encoding="utf-8")
    git(project, "commit", "-q", "-m", "later", "b.txt")
    (way.path / "b.txt").write_bytes(b"second way\n")
    assert ways.plan_keep(_as_ready(way)).conflicts == ["b.txt"]


def test_what_is_committed_in_the_copy_is_brought_in_too(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "b.txt").write_bytes(b"second way\n")
    (way.path / "new.txt").write_bytes(b"new\n")
    git(way.path, "add", "b.txt", "new.txt")
    git(way.path, "commit", "-q", "-m", "in the copy")
    way = _as_ready(way)
    ways.apply_keep(way, ways.plan_keep(way))
    assert (project / "b.txt").read_bytes() == b"second way\n"
    assert (project / "new.txt").read_bytes() == b"new\n"
    assert ways.plan_keep(way).writes == []


@pytest.mark.skipif(os.name == "nt", reason="no umask on Windows")
def test_another_umask_is_no_conflict(tmp_path):
    project = repo(tmp_path)
    (project / "b.txt").chmod(0o664)
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "b.txt").write_bytes(b"second way\n")
    keep = ways.plan_keep(_as_ready(way))
    assert keep.conflicts == [] and "b.txt" in [relative for relative, *_rest in keep.writes]


def test_line_ends_of_a_checkout_are_no_conflict(tmp_path):
    project = repo(tmp_path)
    (project / ".gitattributes").write_text("b.txt text eol=crlf\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "line ends")
    (project / "b.txt").unlink()
    git(project, "checkout", "--", "b.txt")
    assert (project / "b.txt").read_bytes() == b"b\r\n"
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    (way.path / "b.txt").write_bytes(b"second way\r\n")
    assert ways.plan_keep(_as_ready(way)).conflicts == []


def test_a_main_folder_without_the_line_ends_of_a_checkout_is_no_conflict_either(tmp_path):
    project = repo(tmp_path)
    (project / ".gitattributes").write_bytes(b"b.txt text eol=crlf\n")
    (project / "b.txt").write_bytes(b"b\n")  # As an editor or Anka wrote it.
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "line ends")
    two = request(project, [("a.txt", b"one\n")])
    way, _unknown = make_copy(project, two)
    assert (way.path / "b.txt").read_bytes() == b"b\r\n"
    (way.path / "b.txt").write_bytes(b"second way\r\n")
    assert ways.plan_keep(_as_ready(way)).conflicts == []


def test_the_approval_says_what_is_put_back_and_what_it_leaves_out(tmp_path):
    project = repo(tmp_path)
    two = request(project, [("a.txt", b"one\n"), ("long.txt", b"x\n" * 100)])
    way, _unknown = make_copy(project, two)
    text = "\n".join(ways.show(ways.plan_keep(_as_ready(way))))
    assert "Put back to what they were before that request: a.txt, long.txt" in text
    assert "more lines" in text
