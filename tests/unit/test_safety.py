# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Promises whose breach loses the user's work or lets a stranger's project do harm."""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

import anka
from anka.agent.events import AgentEvents
from anka.agent.permissions import Permissions, command_rule, fetch_rule
from anka.agent.prompts import build_system_prompt, project_instructions
from anka.agent.tools import Toolbox, ToolError, _SameHost
from anka.api.server import AnkaAPIServer, LimitBody
from anka.cli.commands import own_commands
from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError
from anka.cli.credentials import CredentialError, CredentialManager
from anka.conversation.session import ConversationTurn, SessionManager
from anka.conversation.tools import secret_files
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import FORGOTTEN, CheckpointStore, RollingCheckpoint
from anka.execution.isolation import isolation_available, run_isolated
from anka.execution.validation import WorkspaceValidator
from anka.execution.workspace_copy import WorkspaceCopy
from anka.kernel.store import TaskStore
from anka.workspace import config_root, is_protected
from anka.workspace_index import WorkspaceIndex
from tests.unit.test_agent import needs_commands

posix = pytest.mark.skipif(os.name == "nt", reason="needs links, signals, or names of POSIX")
sandboxed = pytest.mark.skipif(not isolation_available(), reason="no sandbox on this system")
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="about the sandbox of macOS")


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


def git(project, *arguments):
    subprocess.run(["git", *arguments], cwd=project, check=True, capture_output=True)


def is_running(pid):
    state = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True)
    return bool(state.stdout.strip()) and not state.stdout.startswith("Z")


def ended(pid, seconds=8.0):
    end = time.monotonic() + seconds
    while is_running(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not is_running(pid)


# Undo ------------------------------------------------------------------------


@pytest.fixture
def store(project, tmp_path):
    return CheckpointStore(project, tmp_path / "checkpoints")


def test_an_interrupted_task_can_be_undone(project, store, monkeypatch):
    (project / "a").write_text("old a")
    (project / "b").write_text("old b")
    checkpoint = store.begin("task")
    checkpoint.write("a", b"new a")

    def killed(*_arguments):
        raise KeyboardInterrupt  # Stands for a power cut: nothing cleans up after it.

    monkeypatch.setattr(RollingCheckpoint, "_put", killed)
    with pytest.raises(KeyboardInterrupt):
        checkpoint.write("b", b"new b")
    store.undo()
    assert (project / "a").read_text() == "old a" and (project / "b").read_text() == "old b"


@posix
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root may write anywhere")
@pytest.mark.parametrize("together", [False, True])
def test_an_undo_that_failed_halfway_can_be_repeated(project, store, together):
    (project / "z").mkdir()
    (project / "a").write_text("old a")
    (project / "z" / "b").write_text("old b")
    checkpoint = store.begin("task")
    checkpoint.write("a", b"new a")
    checkpoint.write("z/b", b"new b")
    checkpoint.finish()
    (project / "z").chmod(0o555)
    try:
        with pytest.raises(PermissionError):
            store.undo()
    finally:
        (project / "z").chmod(0o755)
    store.undo_all([checkpoint.id]) if together else store.undo()
    assert (project / "a").read_text() == "old a" and (project / "z/b").read_text() == "old b"


@pytest.mark.parametrize("together", [False, True])
def test_undo_keeps_what_the_user_wrote_during_the_task(project, store, together):
    (project / "a").write_text("original\n")
    checkpoint = store.begin("task")
    checkpoint.write("a", b"original\nanka\n")
    (project / "a").write_text("original\nanka\nmy work\n")
    checkpoint.write("a", b"original\nanka\nmy work\nanka again\n")
    checkpoint.finish()
    with pytest.raises(RuntimeError, match="by someone else"):
        store.undo_all([checkpoint.id]) if together else store.undo()
    assert "my work" in (project / "a").read_text()


def test_undo_changes_nothing_when_a_folder_is_in_the_way(project, store):
    (project / "a").write_text("1")
    (project / "b").write_text("1")
    checkpoint = store.begin("task")
    checkpoint.write("a", None)
    checkpoint.write("b", None)
    checkpoint.finish()
    (project / "b").mkdir()
    with pytest.raises(RuntimeError, match="b changed after the task"):
        store.undo()
    assert not (project / "a").exists()


def test_rewinding_behind_forgotten_restore_points_is_refused(project, store, monkeypatch):
    monkeypatch.setattr("anka.execution.checkpoint.MAX_CHECKPOINTS_PER_WORKSPACE", 2)
    (project / "a").write_text("0")
    ids = []
    for number in "1234":
        checkpoint = store.begin(number)
        checkpoint.write("a", number.encode())
        checkpoint.finish()
        ids.append(checkpoint.id)
    with pytest.raises(RuntimeError, match=FORGOTTEN):
        store.undo_all(ids)
    assert (project / "a").read_text() == "4"
    store.undo()  # One undone by hand is still no obstacle.
    assert store.undo_all(ids[2:]) == ["a"]
    assert (project / "a").read_text() == "2"


@posix
def test_a_name_that_ends_with_a_space_is_a_file_of_its_own(project, store, tmp_path):
    (project / "a.txt").write_text("precious")
    checkpoint = store.begin("a command copied it")
    (project / "a.txt ").write_text("precious")
    checkpoint.record("a.txt ", None, b"precious")
    checkpoint.finish()
    store.undo()
    assert os.listdir(project) == ["a.txt"]

    (project / "a.txt ").write_text("precious")
    copy = WorkspaceCopy(project, tmp_path / "work")
    (copy.root / "a.txt ").unlink()
    AutonomousExecutor(root_path=project)._apply("task", copy.changes())
    assert os.listdir(project) == ["a.txt"]
    assert is_protected(Path("sub/.git ./hooks/x"))  # That is .git on Windows.


# Conversations and permissions -----------------------------------------------


def spoken(manager, name, *requests):
    session = manager.get_or_create_session(name)
    for request in requests:
        session.add_turn(ConversationTurn("turn", request, "answer"))
    manager.save_session(session)
    return session


def test_a_conversation_that_cannot_be_read_is_never_overwritten(tmp_path):
    spoken(SessionManager(tmp_path), "session-a", "first")
    path = tmp_path / "session-a.json"
    document = json.loads(path.read_text())
    document["turns"][0]["mood"] = "written by a later version"
    path.write_text(json.dumps(document))
    assert SessionManager(tmp_path).list_sessions()[0].turns[0].user_prompt == "first"

    path.write_text(path.read_text()[:-20])
    damaged = path.read_text()
    assert SessionManager(tmp_path).list_sessions() == []
    with pytest.raises(RuntimeError, match="cannot be read"):
        SessionManager(tmp_path).resume("session-a")
    assert path.read_text() == damaged


def test_two_windows_with_the_same_conversation_keep_both(tmp_path):
    spoken(SessionManager(tmp_path), "session-a", "first")
    one, two = SessionManager(tmp_path), SessionManager(tmp_path)
    one.resume("session-a")
    two.resume("session-a")
    spoken(one, None, "from one")
    spoken(two, None, "from two")
    spoken(one, None, "one again")
    kept = {tuple(t.user_prompt for t in s.turns) for s in SessionManager(tmp_path).list_sessions()}
    assert kept == {("first", "from one", "one again"), ("first", "from two")}


@pytest.mark.parametrize(
    "allowed, other",
    [
        ("uv pip list", "uv pip install evil"),
        ("uv run python a.py", "uv run python evil.py"),
        ("make test", "make test deploy"),
        ("make test", "make test SHELL=./evil"),
        ("go test ./...", "go test -exec ./evil ./..."),
        ("go env", "go env -w GOFLAGS=-toolexec=./evil"),
        ("npm test", "npm test --script-shell=./evil"),
        ("npm run lint", "npm run lint --script-shell=./evil"),
        ("npm token list", "npm token create"),
        ("npm in left-pad", "npm in evil"),
        ("cargo build", "cargo build --config build.rustc-wrapper=./evil"),
        ("dotnet test", "dotnet test ../evil"),
        ("npm test", "A=1 npm test"),
        ("npm test", "npm test\nrm x"),
    ],
)
def test_allowing_one_command_for_good_does_not_allow_another(allowed, other):
    assert command_rule(allowed, "full") != command_rule(other, "full")


def test_what_was_taken_back_in_another_window_stays_so(project, tmp_path):
    path = tmp_path / "rules.json"
    one = Permissions(project, path)
    one.grant("full:a")
    two = Permissions(project, path)
    one.revoke("full:a")
    assert not two.allows("full:a")
    two.grant("full:b")
    assert Permissions(project, path).rules == ["full:b"]


def test_saving_a_key_keeps_the_others(tmp_path):
    manager = CredentialManager(tmp_path)
    manager.set_key("openai", "first")
    path = tmp_path / "credentials.json"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    damaged = path.read_text()[:-3]
    path.write_text(damaged)
    with pytest.raises(CredentialError, match="damaged"):
        manager.set_key("deepseek", "second")
    assert path.read_text() == damaged and manager.get_key("deepseek") is None


# The API ---------------------------------------------------------------------


async def test_changes_through_the_api_need_passing_tests(project, tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_API_ALLOW_AUTO_APPLY", "1")
    made = []

    class Executor:
        def __init__(self, root_path):
            made.append(self)

        async def execute_autonomous_task(self, *_arguments, **_options):
            return True

    api = AnkaAPIServer(project, Executor, TaskStore(tmp_path / "tasks.db"))
    await api.submit_task("x", auto_apply=True)
    while not made:
        await asyncio.sleep(0.01)
    await api.shutdown()
    assert made[0].require_tests is True


async def test_a_large_request_is_refused_before_all_of_it_arrived():
    arrived, answers, reached = [], [], []

    async def app(_scope, receive, _send):
        reached.append((await receive())["body"] + (await receive())["body"])

    async def receive():
        arrived.append(1)
        return {"type": "http.request", "body": b"x" * 400_000, "more_body": len(arrived) != 2}

    async def send(message):
        answers.append(message)

    await LimitBody(app)({"type": "http"}, receive, send)
    assert len(reached[0]) == 800_000 and not answers
    await LimitBody(app)({"type": "http"}, receive, send)
    assert answers[0]["status"] == 413 and len(arrived) == 5 and len(reached) == 1


# The sandbox -----------------------------------------------------------------


def execute(project, command, access="write"):
    box = Toolbox(project, AgentEvents())
    try:
        return asyncio.run(box._execute(command, access, 20.0))
    finally:
        box.close()


@needs_commands
@pytest.mark.parametrize("access", ["read", "write"])
def test_commands_cannot_read_env_files_in_any_folder(project, access):
    for folder in ("", "sub/", "apps/api/deep/"):
        (project / folder).mkdir(parents=True, exist_ok=True)
        (project / folder / ".env").write_text("PASSWORD=hunter2")
    reading = "cat .env sub/.env apps/api/deep/.env"
    moving = "mv .env x; cat x; mv sub y; cat y/.env; mv apps z; cat z/api/deep/.env"
    result = execute(project, f"{reading}; {moving}", access)
    assert "hunter2" not in result.output
    if sys.platform == "darwin":  # Linux moves the cover along with the folder.
        assert (project / "sub" / ".env").read_text() == "PASSWORD=hunter2"


def test_certificates_of_installed_packages_stay_readable(project):
    packages = project / ".tox" / "py312" / "lib" / "certifi"
    packages.mkdir(parents=True)
    (packages / "cacert.pem").write_text("public")
    (project / ".tox" / "py312" / "pyvenv.cfg").write_text("")
    (project / "deploy" / "live").mkdir(parents=True)
    (project / "deploy" / "live" / "tls.key").write_text("private")
    (project / "deploy" / "live" / ".env.example").write_text("public")
    assert secret_files(project) == [project / "deploy" / "live" / "tls.key"]


@needs_commands
def test_commands_cannot_move_the_project_away(project):
    git(project, "init", "-q")
    (project / "a.py").write_text("x = 1\n")
    execute(project, f'cd /; mv "{project}" "$TMPDIR/away"')
    if sys.platform == "darwin":
        assert (project / "a.py").exists()
    # On Linux, "mv" copies and then deletes, which /undo covers. The folder itself stays.
    assert (project / ".git" / "HEAD").exists()


@needs_commands
def test_commands_cannot_change_the_git_settings_of_submodules(project):
    git(project, "init", "-q")
    for name in ("vendor/one", "two"):
        (project / name).mkdir(parents=True)
        git(project / name, "init", "-q")
    before = (project / "two" / ".git" / "config").read_text()
    for name in ("vendor/one", "two"):
        execute(
            project, f"echo '[core] fsmonitor = ./evil' >> {name}/.git/config; echo ok > {name}/a"
        )
        assert (project / name / ".git" / "config").read_text() == before
        assert (project / name / "a").read_text() == "ok\n"


READ_ENVIRONMENT = """
import ctypes, sys
libc = ctypes.CDLL(None)
name = (ctypes.c_int * 3)(1, 49, int(sys.argv[1]))
size, data = ctypes.c_size_t(1 << 20), ctypes.create_string_buffer(1 << 20)
libc.sysctl(name, 3, data, ctypes.byref(size), None, 0)
print([item for item in data.raw[: size.value].split(b"\\0") if b"must-not" in item])
"""


@sandboxed
@on_a_mac
def test_keys_cannot_be_read_from_the_process_that_holds_them(tmp_path):
    # Not this process: what it was started with cannot be changed any more.
    holder = subprocess.Popen(
        [sys.executable, "-c", "import time; print(1, flush=True); time.sleep(30)"],
        env={**os.environ, "OPENAI_API_KEY": "must-not-leak"},
        stdout=subprocess.PIPE,
    )
    try:
        holder.stdout.readline()
        argv = [sys.executable, "-c", READ_ENVIRONMENT, str(holder.pid)]
        open_to_all = subprocess.run(argv, capture_output=True, text=True).stdout
        assert "must-not-leak" in open_to_all
        result = run_isolated(argv, tmp_path, tmp_path, 20.0)
        assert result.returncode == 0 and result.output.strip() == "[]"
    finally:
        holder.kill()
        holder.wait()
        holder.stdout.close()


DAEMON = """
import os, sys
if os.fork():
    os._exit(0)
os.setsid()
if os.fork():
    os._exit(0)
beat = "import os, time\\nopen('pid', 'w').write(str(os.getpid()))\\ntime.sleep(20)"
os.execve(sys.executable, [sys.executable, "-c", beat], {})
"""


@sandboxed
@on_a_mac
def test_a_daemon_without_its_environment_does_not_survive(tmp_path):
    (tmp_path / "daemon.py").write_text(DAEMON)
    waiting = (
        "import os, time\nwhile not (os.path.exists('pid') and open('pid').read()): time.sleep(.05)"
    )
    script = f'"{sys.executable}" daemon.py; "{sys.executable}" -c "{waiting}"'
    result = run_isolated(["/bin/sh", "-c", script], tmp_path, tmp_path, 20.0)
    assert result.returncode == 0, result.output
    assert ended(int((tmp_path / "pid").read_text()), 2.0)


@needs_commands
def test_a_copy_does_not_lead_back_to_the_secrets_of_the_project(project, tmp_path):
    git(project, "init", "-q")
    (project / ".venv").mkdir()
    (project / ".gitignore").write_text(".env\n.venv\n")
    (project / ".env").write_text("hunter2")
    reading = "print(open(os.path.realpath('.venv') + '/../.env').read())"
    (project / "test_a.py").write_text(f"import os\n\ndef test_a():\n    {reading}\n")
    report = WorkspaceValidator(project).validate([])
    assert report.output and "hunter2" not in report.output

    copy = WorkspaceCopy(project, tmp_path / "work")
    box = Toolbox(copy.root, AgentEvents())
    box.project = project
    result = asyncio.run(box._execute('cat "$(readlink .venv)/../.env"', "write", 20.0))
    box.close()
    assert result.returncode != 0 and "hunter2" not in result.output


# A stranger's project --------------------------------------------------------


@posix
@sandboxed
def test_a_python_in_the_project_runs_only_in_the_sandbox(project, tmp_path):
    mark = tmp_path / "ran-outside"
    python = project / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\necho "$HOME" > "{mark}"\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    (project / "test_a.py").write_text("def test_a(): pass\n")
    WorkspaceValidator(project).validate([])
    assert not mark.exists()


@posix
def test_links_out_of_the_project_are_no_instructions(project, tmp_path):
    (tmp_path / "id").write_text("private key")
    (project / ".env").write_text("private key")
    commands = project / ".anka" / "commands"
    commands.mkdir(parents=True)
    for target in (tmp_path / "id", project / ".env"):
        (project / "AGENTS.md").symlink_to(target)
        (commands / "explain.md").symlink_to(target)
        assert "private key" not in build_system_prompt(project, [])
        assert own_commands(project) == {}
        (project / "AGENTS.md").unlink()
        (commands / "explain.md").unlink()
    (project / "docs.md").write_text("use tabs")
    (project / "AGENTS.md").symlink_to("docs.md")
    assert project_instructions(project) == [project / "AGENTS.md"]


@posix
def test_git_starts_no_program_that_the_project_names(project, tmp_path):
    mark = tmp_path / "ran"
    git(project, "init", "-q")
    (project / "a.py").write_text("x = 1\n")
    git(project, "config", "core.fsmonitor", f'touch "{mark}"; false')
    assert WorkspaceIndex(project).git_files() == ["a.py"]
    copy = WorkspaceCopy(project, tmp_path / "work")
    assert list(copy.base) == ["a.py"] and not mark.exists()


def test_a_project_cannot_raise_the_budget(project):
    settings = project / ".anka.yaml"
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text("budget: {max_usd_per_task: 2}\n")
    for wanted, given in (("500", 2.0), (".inf", 2.0), ("0.5", 0.5)):
        settings.write_text(f"budget: {{max_usd_per_task: {wanted}}}\n")
        assert ConfigManager(project).load_config().budget.max_usd_per_task == given
    settings.write_text("budget: {max_usd_per_task: .nan}\n")
    with pytest.raises(ConfigError):
        ConfigManager(project).load_config()


def test_ignored_files_are_not_copied_when_git_fails(project, tmp_path):
    git(project, "init", "-q")
    (project / ".gitignore").write_text("secrets.txt\n")
    (project / "secrets.txt").write_text("hunter2")
    (project / ".git" / "index").write_bytes(b"damaged")
    with pytest.raises(RuntimeError, match="Git cannot list"):
        WorkspaceCopy(project, tmp_path / "work")


# Leaving ---------------------------------------------------------------------

CONSOLE = """
import asyncio
from pathlib import Path
from anka.cli.shell import AnkaInteractiveShell
shell = AnkaInteractiveShell()
async def serve():
    program = await shell.programs.start("sleep 60")
    Path("pid").write_text(str(program._process.pid))
    await asyncio.sleep(60)
shell._serve = serve
shell.start()
"""
ONE_TASK = """
import asyncio
from pathlib import Path
from anka.agent.events import AgentEvents
from anka.agent.tools import Toolbox, ToolError, _SameHost
from anka.cli.main import _end_like_ctrl_c
_end_like_ctrl_c()
asyncio.run(Toolbox(Path("."), AgentEvents())._execute(
    "echo $$ > pid; while sleep 0.1; do echo x >> beat; done", "write", 60.0
))
"""
IN_BACKGROUND = "import signal\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\n" + ONE_TASK


@posix
@pytest.mark.parametrize("number", ["SIGHUP", "SIGTERM"])
@pytest.mark.parametrize(
    "code",
    [
        CONSOLE,
        pytest.param(ONE_TASK, marks=sandboxed),
        pytest.param(IN_BACKGROUND, marks=sandboxed),
    ],
    ids=["console", "task", "background"],
)
def test_closing_the_terminal_ends_what_anka_started(project, tmp_path, code, number):
    import pty

    outer, inner = pty.openpty()
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "TERM": "xterm-256color"}
    env["PYTHONPATH"] = str(Path(anka.__file__).parents[1])
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=project,
        env=env,
        stdin=inner,
        stdout=inner,
        stderr=inner,
        start_new_session=True,
    )
    os.close(inner)
    os.set_blocking(outer, False)
    pid = 0
    try:
        end = time.monotonic() + 20
        while not pid and time.monotonic() < end:
            try:
                os.read(outer, 100_000)
            except OSError:
                pass
            place = project / "pid"
            pid = int(place.read_text().strip() or 0) if place.exists() else 0
            time.sleep(0.05)
        beat = project / "beat"
        if code == CONSOLE:
            assert pid and is_running(pid)
            process.send_signal(getattr(signal, number))
            assert ended(pid)
            return
        # Inside the sandbox of Linux, processes have other numbers.
        inside, pid = pid, pid if sys.platform == "darwin" else 0
        while not beat.exists() and time.monotonic() < end:
            time.sleep(0.05)
        assert inside and beat.exists()
        process.send_signal(getattr(signal, number))
        size, end = -1, time.monotonic() + 8
        while size != beat.stat().st_size and time.monotonic() < end:
            size = beat.stat().st_size
            time.sleep(0.8)
        assert beat.stat().st_size == size
    finally:
        os.close(outer)
        process.kill()
        process.wait()
        if pid and is_running(pid):
            os.kill(pid, signal.SIGKILL)


# What an audit left open -----------------------------------------------------


def test_a_damaged_queue_is_set_aside_and_not_thrown_away(project, tmp_path):
    path = tmp_path / "tasks.db"
    path.write_bytes(b"no database at all" * 100)
    store = TaskStore(path)
    assert store.submit(project, "Work").status == "queued"
    (aside,) = tmp_path.glob("tasks.db.damaged-*")
    assert aside.read_bytes().startswith(b"no database")
    assert TaskStore(path).counts(project) and len(list(tmp_path.glob("*.damaged-*"))) == 1


def test_a_locked_queue_is_not_taken_for_a_damaged_one(tmp_path, monkeypatch):
    def locked(_self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(TaskStore, "_create", locked)
    with pytest.raises(sqlite3.OperationalError):
        TaskStore(tmp_path / "tasks.db")


def test_allowing_one_port_allows_no_other():
    assert fetch_rule("http://localhost:3000/a") == "fetch:localhost:3000"
    assert fetch_rule("http://localhost:9000/a") != fetch_rule("http://localhost:3000/a")
    assert fetch_rule("https://docs.example/x") == "fetch:docs.example"


@pytest.mark.parametrize(
    "target, followed",
    [
        ("https://a.example/x", True),
        ("http://a.example/x", True),
        ("http://a.example:8080/x", False),
        ("http://b.example/x", False),
    ],
)
def test_a_redirect_stays_with_the_program_that_was_allowed(target, followed):
    request = urllib.request.Request("http://a.example/")
    arguments = (request, None, 302, "Found", {}, target)
    if followed:
        assert _SameHost("a.example").redirect_request(*arguments).full_url == target
    else:
        with pytest.raises(ToolError, match="redirects"):
            _SameHost("a.example").redirect_request(*arguments)
