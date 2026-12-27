# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The sandbox on Windows: ways out of it, and that it leaves nothing behind."""

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

from anka.execution import winbox
from anka.execution.isolation import commands_isolated, isolation_available, run_isolated
from anka.execution.process import WINDOWS, link_folder
from anka.execution.validation import ValidationStatus, WorkspaceValidator

on_windows = pytest.mark.skipif(not WINDOWS, reason="for Windows")
sandboxed = pytest.mark.skipif(
    not WINDOWS or not isolation_available(), reason="no sandbox of Windows"
)
REPOSITORY = Path(__file__).resolve().parent.parent.parent


@pytest.fixture
def scratch(tmp_path):
    path = tmp_path / "scratch"
    path.mkdir()
    return path


@pytest.fixture
def outside(tmp_path):
    path = tmp_path / "outside"
    path.mkdir()
    (path / "secret.txt").write_text("top-secret", encoding="utf-8")
    return path


def run(scratch, code, timeout=30.0, **kwargs):
    return run_isolated(
        [sys.executable, "-c", textwrap.dedent(code)], scratch, scratch, timeout, **kwargs
    )


@on_windows
def test_the_sandbox_works_where_the_tests_say_it_must():
    # GitHub's machines have it; without this, all the tests below could be skipped unnoticed.
    if os.environ.get("ANKA_TEST_SANDBOX") == "1":
        closed = [Path.home().resolve()]
        assert winbox.self_test(closed) == ""
        assert isolation_available()
    assert not commands_isolated()


def test_a_sid_reads_the_same_as_text():
    capability, name = map(winbox.sid_text, winbox.new_key())
    assert capability.startswith("S-1-15-3-1024-") and name.startswith("S-1-5-21-")
    key = winbox.new_key()
    assert tuple(winbox.sid_bytes(winbox.sid_text(sid)) for sid in key) == key
    assert winbox.sid_bytes("S-1-1-0") == bytes.fromhex("010100000000000100000000")


def python_at(folder):
    (folder / "Lib").mkdir(parents=True)
    (folder / "Lib" / "os.py").write_text("")
    (folder / "python.exe").write_text("")
    return folder / "python.exe"


def test_the_help_for_python_is_python():
    compile(winbox.HELP, "sitecustomize.py", "exec")


def test_only_folders_of_python_are_opened(tmp_path):
    program = python_at(tmp_path / "python")
    assert winbox.python_folders(program) == [program.parent.resolve()]
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_text("")
    assert winbox.python_folders(scripts / "python.exe") is None
    # A project can bring its own .venv; what that calls Python must be one.
    private = tmp_path / "private"
    private.mkdir()
    settings = scripts.parent / "pyvenv.cfg"
    settings.write_text(f"home = {private}\n")
    assert winbox.python_folders(scripts / "python.exe") is None
    settings.write_text("home = ..\n")
    assert winbox.python_folders(scripts / "python.exe") is None
    settings.write_text(f"home = {program.parent}\nversion = 3.12\n")
    assert winbox.python_folders(scripts / "python.exe") == [
        scripts.parent.resolve(),
        program.parent.resolve(),
    ]


def test_programs_are_not_looked_for_in_the_current_folder(tmp_path, monkeypatch):
    python_at(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert winbox.find_program("python.exe", ".") is None
    assert winbox.find_program("./python.exe", str(tmp_path)) is None
    assert not winbox.can_run([], "")


@sandboxed
def test_only_python_runs_inside(scratch):
    with pytest.raises(RuntimeError, match="only Python"):
        run_isolated(["cmd", "/c", "echo"], scratch, scratch, 10.0)


@sandboxed
def test_a_folder_that_is_no_copy_is_refused(scratch, outside):
    with pytest.raises(RuntimeError, match="not a copy"):
        run_isolated([sys.executable, "-c", ""], outside, scratch, 10.0)


@sandboxed
def test_files_of_the_user_cannot_be_read(scratch, outside):
    result = run(scratch, f"print(open({str(outside / 'secret.txt')!r}).read())")
    assert result.returncode != 0 and "top-secret" not in result.output
    result = run(scratch, f"import os; print(os.listdir({str(Path.home())!r}))")
    assert "PermissionError" in result.output


@sandboxed
def test_a_hidden_file_in_the_open_folder_stays_closed(scratch):
    (scratch / "part").mkdir()
    secret = scratch / "part" / ".env"
    secret.write_text("top-secret", encoding="utf-8")
    code = """
        import os
        for name in ("part/.env", "part/.env::$DATA"):
            try:
                print(open(name).read())
            except OSError:
                print("closed")
        for action in (lambda: os.rename("part/.env", "x"), lambda: os.remove("part/.env")):
            try:
                action()
                print("done")
            except OSError:
                print("closed")
        os.rename("part", "other")
        print(open("other/.env").read())
        """
    result = run(scratch, code, hidden=[secret])
    assert result.output.split().count("closed") == 4, result.output
    assert "top-secret" not in result.output and "done" not in result.output.split()
    assert (scratch / "other" / ".env").read_text(encoding="utf-8") == "top-secret"


@sandboxed
def test_no_link_leads_outside(scratch, outside):
    # Made by the program itself, and one that was there before.
    link_folder(scratch / "before", outside)
    code = f"""
        import os, _winapi
        target = {str(outside)!r}
        file = os.path.join(target, "secret.txt")
        def tried(action):
            try:
                print("RESULT", action())
            except OSError:
                print("closed")
        tried(lambda: open("before/secret.txt").read())
        tried(lambda: open("before/new.txt", "w"))
        def junction():
            _winapi.CreateJunction(target, "junction")
            return open("junction/secret.txt").read()
        tried(junction)
        def symlink():
            os.symlink(file, "symlink")
            return open("symlink").read()
        tried(symlink)
        tried(lambda: os.link(file, "hard"))
        tried(lambda: open(file + ":stream", "w"))
        """
    result = run(scratch, code)
    assert result.output.split() == ["closed"] * 6, result.output
    assert [item.name for item in outside.iterdir()] == ["secret.txt"]


@sandboxed
def test_a_file_with_a_second_name_outside_is_not_opened(scratch, outside):
    os.link(outside / "secret.txt", scratch / "hard")
    result = run(scratch, "open('hard', 'a').write('changed')")
    assert result.returncode != 0
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "top-secret"


@sandboxed
def test_network_shares_are_closed(scratch):
    drive = Path.home().drive[0]
    code = f"""
        import os
        for path in (r"\\\\127.0.0.1\\{drive}$", r"\\\\localhost\\{drive}$\\Users"):
            try:
                print("LISTED", os.listdir(path))
            except OSError as error:
                print("closed", error.winerror)
        """
    result = run(scratch, code)
    assert result.output.count("closed") == 2, result.output


@sandboxed
def test_nothing_reaches_the_network(scratch):
    with socket.create_server(("0.0.0.0", 0)) as server:
        server.settimeout(0.5)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("0.0.0.0", 0))
        udp.settimeout(0.5)
        code = f"""
            import socket
            own = socket.gethostname()
            for host in ("127.0.0.1", "127.0.0.2", own, "192.0.2.1"):
                try:
                    socket.create_connection((host, {server.getsockname()[1]}), 1)
                    print("CONNECTED")
                except OSError:
                    print("closed")
                try:
                    socket.socket(2, 2).sendto(b"x", (host, {udp.getsockname()[1]}))
                except OSError:
                    pass
            try:
                print("RESOLVED", socket.getaddrinfo("example.com", 443))
            except OSError:
                print("closed")
            """
        result = run(scratch, code)
        assert result.output.split() == ["closed"] * 5, result.output
        with pytest.raises(OSError):
            server.accept()
        with pytest.raises(OSError), udp:
            udp.recv(1)


@sandboxed
def test_programs_inside_talk_to_each_other(scratch):
    (scratch / "pool.py").write_text(
        "import asyncio, multiprocessing, os, subprocess, sys, tempfile\n"
        "async def child():\n"
        "    process = await asyncio.create_subprocess_exec(\n"
        "        sys.executable, '-c', 'print(7)', stdout=subprocess.PIPE)\n"
        "    return (await process.communicate())[0].split()\n"
        "if __name__ == '__main__':\n"
        "    with multiprocessing.get_context('spawn').Pool(2) as pool:\n"
        "        assert pool.map(abs, [-1, -2]) == [1, 2]\n"
        "    assert asyncio.run(child()) == [b'7']\n"
        "    with tempfile.TemporaryDirectory() as folder:\n"
        "        open(os.path.join(folder, 'x'), 'w').close()\n"
        "    subprocess.run([sys.executable, '-c', ''], stdin=subprocess.DEVNULL, check=True)\n"
    )
    result = run_isolated([sys.executable, "pool.py"], scratch, scratch, 60.0)
    assert result.returncode == 0, result.output


@sandboxed
def test_the_registry_of_the_user_is_closed(scratch):
    code = """
        import winreg
        for name in ("", "Environment", "Software"):
            for access in (winreg.KEY_READ, winreg.KEY_SET_VALUE):
                try:
                    winreg.OpenKey(winreg.HKEY_CURRENT_USER, name, 0, access)
                    print("OPEN", name)
                except OSError:
                    print("closed")
        """
    result = run(scratch, code)
    assert result.output.split() == ["closed"] * 6, result.output


@sandboxed
def test_other_processes_and_their_pipes_are_closed(scratch):
    from multiprocessing.connection import Listener

    with Listener(rf"\\.\pipe\anka-test-{os.getpid()}", "AF_PIPE") as listener:
        code = f"""
            import ctypes
            kernel = ctypes.WinDLL("kernel32")
            print([bool(kernel.OpenProcess(right, 0, {os.getpid()})) for right in (1, 16, 64, 1024)])
            kernel.CreateFileW.restype = ctypes.c_void_p
            handle = kernel.CreateFileW({listener.address!r}, 0xC0000000, 0, None, 3, 0, None)
            print(handle == ctypes.c_void_p(-1).value)
            """
        result = run(scratch, code)
    assert result.output.splitlines() == ["[False, False, False, False]", "True"], result.output


@sandboxed
def test_no_service_starts_a_program_outside(scratch, outside):
    flag = outside / "escaped"
    code = f"""
        import subprocess
        line = r'cmd /c echo x> "{flag}"'
        shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
        for command in (
            ["schtasks", "/create", "/f", "/tn", "anka-test", "/sc", "once", "/st", "00:00", "/tr", line],
            [*shell, "([wmiclass]'Win32_Process').Create('" + line + "')"],
            [*shell, "[activator]::CreateInstance([type]::GetTypeFromProgID('Shell.Application'))"
             ".ShellExecute('cmd', '/c echo x> \\"{flag}\\"')"],
        ):
            try:
                subprocess.run(command, timeout=15, capture_output=True)
            except (OSError, subprocess.TimeoutExpired):
                pass
        """
    run(scratch, code, timeout=60.0)
    assert not flag.exists()
    query = subprocess.run(["schtasks", "/query", "/tn", "anka-test"], capture_output=True)
    assert query.returncode != 0


@sandboxed
def test_a_child_cannot_leave_the_job(scratch):
    # The beat is appended: a child stopped between emptying and writing would leave no text.
    code = """
        import ctypes, subprocess, sys
        beat = "import time\\nwhile True: open('beat', 'a').write('.'); time.sleep(0.05)"
        try:
            subprocess.Popen([sys.executable, "-c", beat], creationflags=0x01000000)
            print("BROKE AWAY")
        except OSError:
            print("closed")
        # A job of its own is one inside ours.
        kernel = ctypes.WinDLL("kernel32")
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        job = kernel.CreateJobObjectW(None, None)
        child = subprocess.Popen([sys.executable, "-c", beat], creationflags=0x00000208)
        kernel.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(child._handle)))
        import time
        time.sleep(1.5)
        """
    result = run(scratch, code)
    assert result.output.split() == ["closed"], result.output
    before = (scratch / "beat").read_text()
    time.sleep(0.5)
    assert before and (scratch / "beat").read_text() == before


def acls(*roots):
    return {str(path): winbox.acl_of(path) for root in roots for path, _folder in winbox.tree(root)}


KEEPER = """
import sys, tempfile
from pathlib import Path
from anka.execution import isolation, winbox
scratch = Path(sys.argv[1])
if sys.argv[2] == "end":
    print(isolation.run_isolated([sys.executable, "-c", "print('ran')"], scratch, scratch, 30).output)
else:
    code = "import time; print('started', flush=True); time.sleep(120)"
    isolation.run_isolated(
        [sys.executable, "-c", code], scratch, scratch, 100, on_output=lambda text: print(text, flush=True)
    )
"""


@pytest.fixture
def small_python():
    """A .venv, whose folder is small enough to be compared as a whole.

    Not in ``tmp_path``: whose folders those are is said another way than anywhere else.
    """
    folder = Path(tempfile.gettempdir()).resolve() / f"venv-{secrets.token_hex(4)}"
    folder.mkdir()
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)], check=True)
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def keeper(config, scratch, python, how):
    env = {**os.environ, "ANKA_CONFIG_DIR": str(config), "PYTHONPATH": str(REPOSITORY)}
    return subprocess.Popen(
        [str(python / "Scripts" / "python.exe"), "-c", KEEPER, str(scratch), how],
        env=env, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip


def packages():
    folder = Path(os.environ["LOCALAPPDATA"]) / "Packages"
    return {item.name for item in folder.glob("anka-*")} if folder.is_dir() else set()


@sandboxed
def test_rights_are_as_before_afterwards(tmp_path, scratch, small_python):
    before, known = acls(small_python), packages()
    process = keeper(tmp_path / "config", scratch, small_python, "end")
    output, _ = process.communicate(timeout=120)
    assert process.returncode == 0 and "ran" in output
    assert acls(small_python) == before
    assert packages() <= known
    assert not list((tmp_path / "config" / "sandbox").glob("*.journal"))


@sandboxed
def test_a_killed_anka_takes_its_children_along_and_the_next_one_cleans_up(
    tmp_path, scratch, small_python, monkeypatch
):
    before = acls(small_python)
    process = keeper(tmp_path / "config", scratch, small_python, "stay")
    while "started" not in (line := process.stdout.readline()):
        assert line, "it ended early"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    winbox.recover()  # Not while that one lives.
    assert acls(small_python) != before
    # The launcher of a .venv holds the real one in a job, so both go.
    subprocess.run(["taskkill", "/F", "/PID", str(process.pid)], capture_output=True)
    process.wait(10)
    journals = list((tmp_path / "config" / "sandbox").glob("*.journal"))
    assert len(journals) == 1
    deadline = time.monotonic() + 20
    while journals[0].exists() and time.monotonic() < deadline:
        winbox.recover()
        time.sleep(0.2)
    assert not journals[0].exists()
    assert acls(small_python) == before
    shutil.rmtree(scratch)  # Fails while a program inside still runs there.


@sandboxed
def test_a_torn_journal_is_no_obstacle(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    (tmp_path / "sandbox").mkdir()
    journal = tmp_path / "sandbox" / "1-x.journal"
    gone = json.dumps({"folder": str(tmp_path / "gone"), "key": "S-1-15-3-1024-1 S-1-5-21-1"})
    journal.write_text(gone + '\n{"folder": "C:\\\\x', encoding="utf-8")
    winbox.recover()
    assert not journal.exists()


@sandboxed
def test_a_python_change_is_tested(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (root / "test_calc.py").write_text(
        "from calc import add\n\n\ndef test_add(tmp_path):\n    assert add(1, 2) == 3\n"
    )
    report = WorkspaceValidator(root).validate([])
    assert report.status is ValidationStatus.PASSED, report.reason + report.output
    (root / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    assert WorkspaceValidator(root).validate([]).status is ValidationStatus.FAILED


@sandboxed
def test_what_cannot_run_inside_is_not_called_a_failure(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_x():\n    pass\n")
    report = WorkspaceValidator(tmp_path, ["cmd /c exit 1"]).validate([])
    assert report.status is ValidationStatus.NOT_RUN
    assert "only commands of Python" in report.reason
    result = WorkspaceValidator(tmp_path).condition("python -c pass && echo x", [])
    assert not result.ran and not result.met
    assert WorkspaceValidator(tmp_path).condition('python -c "import sys"', []).met


@pytest.mark.parametrize("sign", [".git", ".env"])
def test_an_environment_that_is_the_project_itself_is_not_opened(tmp_path, sign):
    base, project = tmp_path / "python", tmp_path / "project"
    (base / "Lib").mkdir(parents=True)
    (project / "Scripts").mkdir(parents=True)
    for path in (base / "python.exe", base / "Lib" / "os.py", project / "Scripts" / "python.exe"):
        path.write_text("", encoding="utf-8")
    (project / "pyvenv.cfg").write_text(f"home = {base}\n", encoding="utf-8")
    program = project / "Scripts" / "python.exe"
    assert winbox.python_folders(program) == [project.resolve(), base.resolve()]
    (project / sign).write_text("KEY=1", encoding="utf-8")
    assert winbox.python_folders(program) is None
