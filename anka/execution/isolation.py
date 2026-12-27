# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Operating-system isolation for running generated code.

Commands may read the system but can write only inside one scratch directory
and folders the caller names, have no network, and cannot read common
credential stores. When the platform
offers no such mechanism, callers must not run generated code at all.
On Windows only Python runs that way, and only in copies of a project; see winbox.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from anka.execution import winbox
from anka.execution.process import (
    NEW_GROUP,
    WINDOWS,
    OutputFile,
    end_group,
    shell_command,
    watch_group,
)
from anka.workspace import PROTECTED_NAMES, config_root

MAX_OUTPUT_BYTES = 200_000
# Seconds, or a function that gives them: a command in the background may get more time later.
Seconds = Union[float, Callable[[], float]]
MAX_FILE_BYTES = 1024 * 1024 * 1024
SECRET_PATHS = (
    ".anka",
    ".aws",
    ".azure",
    ".cargo/credentials",
    ".cargo/credentials.toml",
    ".claude",
    ".claude.json",
    ".config/gcloud",
    ".config/gh",
    ".docker",
    ".gem/credentials",
    ".gnupg",
    ".gradle/gradle.properties",
    ".kube",
    ".m2/settings-security.xml",
    ".m2/settings.xml",
    ".netrc",
    ".npmrc",
    ".nuget/NuGet",
    ".pypirc",
    ".ssh",
    ".git-credentials",
    "Library/Keychains",
    "Library/Application Support",
    "Library/Cookies",
    ".anka/sign-ins",
)


# For the search for repositories inside the project; a command line has a limit too.
MAX_LOOKED_AT = 5_000
MAX_NESTED = 200
NO_REPOSITORIES = {".git", ".venv", "venv", "node_modules", "__pycache__"}


@dataclass
class CommandResult:
    """Outcome of one isolated command."""

    returncode: Optional[int]
    output: str
    duration_seconds: float
    timed_out: bool = False
    # What the network proxy turned away during the run; empty without one.
    refused: List[str] = field(default_factory=list)


def _secret_paths() -> List[Path]:
    paths = [Path.home() / relative for relative in SECRET_PATHS]
    paths.append(config_root())
    return [path.resolve() for path in paths if path.exists()]


def _quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _protected_pattern() -> str:
    """Match control data at any depth; ".GIT" is ".git" on a Mac."""
    names = "|".join(
        "".join(f"[{c}{c.upper()}]" if c.isalpha() else f"\\{c}" for c in name)
        for name in sorted(PROTECTED_NAMES)
    )
    return f'(regex #"/({names})(/|$)")'


def _folders_around(paths: Sequence[Path], roots: Sequence[Path]) -> List[Path]:
    """Return the writable folders above these files, and the roots themselves."""
    found = set(roots)
    for path in paths:
        above = [folder for folder in path.parents if folder not in found]
        found.update(folder for folder in above if any(root in folder.parents for root in roots))
    return sorted(found)


def _macos_wrapper(
    scratch: Path,
    writable: Sequence[Path] = (),
    hidden: Sequence[Path] = (),
    proxy_port: Optional[int] = None,
    readonly: Sequence[Path] = (),
) -> List[str]:
    secret = [*_secret_paths(), *hidden]
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        # Only the proxy of the user's allowed hosts, which checks every target itself.
        *([f'(allow network-outbound (remote ip "localhost:{proxy_port}"))'] if proxy_port else []),
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny file-write*)",
        f"(allow file-write* (subpath {_quote(scratch)}))",
        '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper"))',
        *(f"(allow file-write* (subpath {_quote(path)}))" for path in writable),
        # Later rules win: Git hooks and Anka's settings stay out of reach.
        *([f"(deny file-write* {_protected_pattern()})"] if writable else []),
        # Folders the user never lets commands write to; a rename away is blocked as well.
        *(f"(deny file-write* (subpath {_quote(path)}))" for path in readonly),
        *(f"(deny file-write-unlink (literal {_quote(path)}))" for path in readonly),
        "(deny mach-lookup"
        ' (global-name "com.apple.SecurityServer")'
        ' (global-name "com.apple.securityd")'
        ' (global-name "com.apple.securityd.xpc"))',
        # LaunchServices and Apple Events would let code act outside the sandbox.
        "(deny appleevent-send)",
        "(deny lsopen)",
        # The environment of other processes holds keys, also that of Anka itself. macOS
        # shows it unless both of these are denied.
        "(deny process-info*)",
        "(allow process-info* (target same-sandbox))",
        '(deny sysctl-read (sysctl-name-prefix "kern.procargs"))',
    ]
    # Rules go by path, so what is moved is no longer covered: neither a secret nor a folder
    # around it may be. Nor the project as a whole, which would end in the scratch folder.
    rules.extend(f"(deny file-read* file-write* (subpath {_quote(path)}))" for path in secret)
    rules.extend(
        f"(deny file-write-unlink (literal {_quote(path)}))"
        for path in _folders_around(secret, writable)
    )
    return ["/usr/bin/sandbox-exec", "-p", "\n".join(rules)]


def _nested_repositories(roots: Sequence[Path]) -> List[Path]:
    """Find the Git data of repositories in these folders, such as submodules.

    Its settings can name programs that the user's own Git would start.
    """
    found: List[Path] = []
    visited, level = 0, list(roots)
    while level and visited < MAX_LOOKED_AT and len(found) < MAX_NESTED:
        deeper: List[Path] = []
        for folder in level:
            visited += 1
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.name == ".git" and folder not in roots:
                            if not entry.is_symlink():
                                found.append(folder / ".git")
                        elif entry.name not in NO_REPOSITORIES and entry.is_dir(
                            follow_symlinks=False
                        ):
                            deeper.append(folder / entry.name)
            except OSError:
                continue
        level = deeper
    return found[:MAX_NESTED]


def _linux_wrapper(
    scratch: Path,
    writable: Sequence[Path] = (),
    hidden: Sequence[Path] = (),
    readonly: Sequence[Path] = (),
) -> List[str]:
    # Its network namespace is empty; commands with network access are refused before this.
    wrapper = [
        "bwrap",
        "--die-with-parent",
        "--unshare-all",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/run",
    ]
    for path in _secret_paths():
        wrapper += (
            ["--tmpfs", str(path)] if path.is_dir() else ["--ro-bind", "/dev/null", str(path)]
        )
    for path in writable:
        wrapper += ["--bind", str(path), str(path)]
        for name in sorted(PROTECTED_NAMES):
            if (path / name).exists():
                wrapper += ["--ro-bind", str(path / name), str(path / name)]
    for path in _nested_repositories(writable):
        wrapper += ["--ro-bind", str(path), str(path)]
    for path in readonly:  # Later mounts win, so this stays read only inside a writable folder.
        wrapper += ["--ro-bind", str(path), str(path)]
    for path in hidden:
        wrapper += (
            ["--tmpfs", str(path)] if path.is_dir() else ["--ro-bind", "/dev/null", str(path)]
        )
    return [*wrapper, "--bind", str(scratch), str(scratch)]


def _wrapper(
    scratch: Path,
    writable: Sequence[Path] = (),
    hidden: Sequence[Path] = (),
    proxy_port: Optional[int] = None,
    readonly: Sequence[Path] = (),
) -> Optional[List[str]]:
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        return _macos_wrapper(scratch, writable, hidden, proxy_port, readonly)
    if proxy_port:
        return None  # Only macOS can open one port and no other; see netproxy.
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        return _linux_wrapper(scratch, writable, hidden, readonly)
    return None


def commands_isolated() -> bool:
    """Whether any shell command can run in the sandbox, also in the project itself.

    Windows would need changed ACLs all over the project, and its shells do not run inside.
    """
    return not WINDOWS and isolation_available()


def runs_isolated(command: Sequence[str], path: Optional[str] = None) -> bool:
    """Whether the sandbox of this system can run this program at all."""
    return not WINDOWS or winbox.can_run(command, path or os.environ.get("PATH", ""))


@lru_cache(maxsize=1)
def isolation_available() -> bool:
    """Probe the sandbox once; an installed but unusable one does not count."""
    if WINDOWS:
        return winbox.available(_closed_on_windows())
    with tempfile.TemporaryDirectory(prefix="anka-probe-") as directory:
        wrapper = _wrapper(Path(directory).resolve())
        if wrapper is None:
            return False
        try:
            probe = subprocess.run(
                [*wrapper, "/bin/sh", "-c", ":"], capture_output=True, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return probe.returncode == 0


def _closed_on_windows() -> List[Path]:
    """No container is ever named in the ACLs of these, or of a folder around them."""
    return [Path.home().resolve(), *_secret_paths()]


def _kill_detached(home: Path) -> None:
    """Stop daemons that left the process group.

    Linux needs no equivalent: its PID namespace dies with the command.
    """
    if sys.platform != "darwin":
        return
    for _attempt in range(5):  # One may start another while we look.
        found = _detached(home)
        if not found:
            return
        for pid in found:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def _detached(home: Path) -> List[int]:
    """Find processes by their unique HOME, or by a sandbox that opens only this scratch folder.

    A program can drop its environment, but never its sandbox.
    """
    listing = subprocess.run(["/bin/ps", "-xEwwo", "pid=,stat=,command="], capture_output=True)
    marker = f"HOME={home}".encode("utf-8")
    inside, outside = home.parent, home.parent.parent
    # Other programs may write to all temporary folders, so to one beside ours as well.
    beside = outside / f"{inside.name}-beside"
    found = []
    for line in listing.stdout.splitlines():
        pid, state, *words = line.split()
        if state.startswith(b"Z"):
            continue  # Has ended already.
        number = int(pid)
        if marker in words or (
            _may_write(number, inside)
            and not _may_write(number, outside)
            and not _may_write(number, beside)
        ):
            found.append(int(pid))
    return found


def _may_write(pid: int, folder: Path) -> bool:
    """Ask macOS whether a process may write to a folder; no if that cannot be told."""
    try:
        check = ctypes.CDLL(None).sandbox_check
    except AttributeError:  # It is not documented, though browsers rely on it.
        return False
    check.argtypes, check.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
    path_without_report = 1 | 0x40000000
    path = ctypes.c_char_p(os.fsencode(folder))
    return bool(check(pid, b"file-write-data", path_without_report, path) == 0)


def run_isolated(
    command: Sequence[str],
    cwd: Path,
    scratch: Path,
    timeout_seconds: Seconds,
    extra_env: Optional[Dict[str, str]] = None,
    cancelled: Optional[threading.Event] = None,
    writable: Sequence[Path] = (),
    hidden: Sequence[Path] = (),
    on_output: Optional[Callable[[str], None]] = None,
    proxy_port: Optional[int] = None,
    readonly: Sequence[Path] = (),
    data: bytes = b"",
) -> CommandResult:
    """Run one command inside the sandbox with a scrubbed environment.

    ``writable`` names further folders the command may change, except for the
    Git and Anka data in them; ``hidden`` files cannot be read; ``readonly`` files and folders
    inside a writable place cannot be changed. ``proxy_port`` is the one
    local port the command may reach, where the proxy of the allowed hosts listens.
    ``on_output`` receives output from this thread.
    """
    if WINDOWS:
        if proxy_port:
            raise RuntimeError("No network access in the sandbox on this system")
        # ``writable`` stays closed: Anka changes no rights outside its own folders.
        cwd, scratch = cwd.resolve(), scratch.resolve()
        for name in ("home", "tmp"):
            (scratch / name).mkdir(exist_ok=True)
        given = {"CI": "1", "PYTHONDONTWRITEBYTECODE": "1", **(extra_env or {})}
        kept = [Path(os.path.abspath(path)) for path in hidden]

        def start(stdin: Any, stdout: Any) -> winbox.Contained:
            return winbox.sandbox.start(
                command, cwd, scratch, given, kept, _closed_on_windows(), stdin, stdout
            )

        return run_command(command, cwd, given, timeout_seconds, cancelled, on_output, start=start)
    argv, env, home = _sandboxed(
        command,
        scratch,
        writable,
        hidden,
        extra_env,
        proxy_port,
        max(1, int(seconds_of(timeout_seconds))),
        readonly,
    )
    return run_command(argv, cwd, env, timeout_seconds, cancelled, on_output, home, data)


def guest_available() -> bool:
    """Whether a project's programs can run in the sandbox here: macOS and Linux only."""
    return not WINDOWS and isolation_available()


def run_guest(
    command: str,
    cwd: Path,
    timeout_seconds: Seconds,
    cancelled: Optional[threading.Event] = None,
    on_output: Optional[Callable[[str], None]] = None,
    data: bytes = b"",
) -> CommandResult:
    """A hook or command a project or a plugin proposed: in the sandbox, no network, and it
    writes only to a scratch folder that is removed after it."""
    if not guest_available():
        raise RuntimeError("the sandbox is needed for a project's programs, and it is not here")
    with tempfile.TemporaryDirectory(prefix="anka-guest-") as scratch:
        return run_isolated(
            shell_command(command),
            cwd,
            Path(scratch),
            timeout_seconds,
            cancelled=cancelled,
            on_output=on_output,
            data=data,
        )


def guest_server_command(
    command: Sequence[str], scratch: Path, extra_env: Dict[str, str], cpu_seconds: int = 3600
) -> Tuple[List[str], Dict[str, str]]:
    """The command line and environment of a project's tool server inside the sandbox."""
    if not guest_available():
        raise RuntimeError("the sandbox is needed for a project's programs, and it is not here")
    argv, env, _home = _sandboxed(command, scratch, (), (), extra_env, None, cpu_seconds)
    return argv, env


def _sandboxed(
    command: Sequence[str],
    scratch: Path,
    writable: Sequence[Path],
    hidden: Sequence[Path],
    extra_env: Optional[Dict[str, str]],
    proxy_port: Optional[int],
    cpu_seconds: int,
    readonly: Sequence[Path] = (),
) -> Tuple[List[str], Dict[str, str], Path]:
    """The command line, environment and home folder of a command inside the sandbox."""
    scratch = scratch.resolve()
    wrapper = _wrapper(
        scratch,
        [path.resolve() for path in writable],
        [path.resolve() for path in hidden],
        proxy_port,
        [path.resolve() for path in readonly],
    )
    if wrapper is None:
        raise RuntimeError("No supported isolation mechanism on this system")
    home = scratch / "home"
    temp = scratch / "tmp"
    home.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    # Built from scratch, so provider keys and tokens never reach generated code.
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "HOME": str(home),
        "TMPDIR": str(temp),
        "CI": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        **(extra_env or {}),
    }
    limits = f'ulimit -t {cpu_seconds}; ulimit -f {MAX_FILE_BYTES // 512}; exec "$@"'
    argv = [*wrapper, "/bin/sh", "-c", limits, "sh", *command]
    return argv, env, home


class SandboxedProcess:
    """A program that runs for a long time inside the sandbox, with its input and output as pipes."""

    def __init__(self, process: subprocess.Popen, home: Optional[Path] = None) -> None:
        self.process = process
        self.home = home
        self.stdin = process.stdin
        self.stdout = process.stdout

    def stop(self) -> None:
        """End it with everything it started, and wait for it."""
        end_group(self.process.pid)
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        if self.home is not None:
            _kill_detached(self.home)
        for pipe in (self.process.stdin, self.process.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass


def start_isolated(
    command: Sequence[str],
    cwd: Path,
    scratch: Path,
    hidden: Sequence[Path] = (),
    cpu_seconds: int = 3600,
) -> SandboxedProcess:
    """Start a long-running command in the sandbox; the caller stops it with ``stop``.

    Like ``run_isolated`` it has no network and cannot write outside ``scratch``.
    """
    argv, env, home = _sandboxed(command, scratch, (), hidden, None, None, cpu_seconds)
    process = subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **NEW_GROUP,
    )
    watch_group(process.pid)
    return SandboxedProcess(process, home)


def agent_command(
    command: Sequence[str],
    scratch: Path,
    writable: Sequence[Path],
    readonly: Sequence[Path] = (),
    proxy_port: Optional[int] = None,
    extra_env: Optional[Dict[str, str]] = None,
) -> Tuple[List[str], Dict[str, str]]:
    """Command line and environment for another coding agent: it writes only in ``writable``.

    Raises RuntimeError where the sandbox cannot run it; the caller then asks the user.
    """
    argv, env, _home = _sandboxed(
        command, scratch, writable, (), extra_env, proxy_port, 3600, readonly
    )
    return argv, env


def user_environment() -> Dict[str, str]:
    """The user's own environment, minus the keys of model providers."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("ANKA_") and not name.endswith("_API_KEY")
    }
    if WINDOWS:  # Python would print in an old code page there.
        env.setdefault("PYTHONUTF8", "1")
        # Set by Anka for itself; the user's own scripts may count on the current folder.
        env.pop("NODEFAULTCURRENTDIRECTORYINEXEPATH", None)
    return env


def hook_environment() -> Dict[str, str]:
    """Only what a program needs to run: no variable that may hold a secret."""
    keep = {
        "PATH", "HOME", "USER", "LOGNAME", "LANG", "TERM", "TMPDIR", "SHELL",
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME",
        "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
        "COMPUTERNAME", "TEMP", "TMP", "PYTHONUTF8",
    }  # fmt: skip
    env = {
        name: value for name, value in os.environ.items() if name in keep or name.startswith("LC_")
    }
    if WINDOWS:
        env.setdefault("PYTHONUTF8", "1")
    return env


def run_hook(
    command: str,
    cwd: Path,
    timeout_seconds: float,
    cancelled: Optional[threading.Event] = None,
    on_output: Optional[Callable[[str], None]] = None,
    data: bytes = b"",
) -> CommandResult:
    """Run a hook of the user: its own folder, and no secret in its environment."""
    return run_command(
        shell_command(command),
        cwd,
        hook_environment(),
        timeout_seconds,
        cancelled,
        on_output,
        None,
        data,
    )


def run_unrestricted(
    command: str,
    cwd: Path,
    timeout_seconds: Seconds,
    cancelled: Optional[threading.Event] = None,
    on_output: Optional[Callable[[str], None]] = None,
    data: bytes = b"",
) -> CommandResult:
    """Run a command the user approved with their own access, minus provider keys."""
    argv = shell_command(command)
    return run_command(
        argv, cwd, user_environment(), timeout_seconds, cancelled, on_output, None, data
    )


def seconds_of(limit: Seconds) -> float:
    """The time limit now: a number, or what a function gives at this moment."""
    return float(limit() if callable(limit) else limit)


def run_command(
    argv: Sequence[str],
    cwd: Path,
    env: Dict[str, str],
    timeout_seconds: Seconds,
    cancelled: Optional[threading.Event] = None,
    on_output: Optional[Callable[[str], None]] = None,
    home: Optional[Path] = None,
    data: bytes = b"",
    start: Optional[Callable[[Any, Any], winbox.Contained]] = None,
) -> CommandResult:
    """Run a program with everything it starts; no sandbox is added here.

    ``start`` starts it in some other way, with these files as its input and output.
    ``timeout_seconds`` may be a function: its value is read again while the command runs.
    """
    started = time.monotonic()
    timed_out = False
    forwarded = 0
    with closing(OutputFile()) as output, tempfile.TemporaryFile() as given:
        given.write(data)
        given.seek(0)
        contained = start(given, output.target) if start is not None else None
        process: Any = contained or subprocess.Popen(
            list(argv),
            cwd=str(cwd),
            env=env,
            stdin=given if data else subprocess.DEVNULL,
            stdout=output.target,
            stderr=subprocess.STDOUT,
            **NEW_GROUP,
        )
        if contained is None:
            watch_group(process.pid)
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled.is_set():
                    raise RuntimeError("The command was cancelled")
                if time.monotonic() - started >= seconds_of(timeout_seconds):
                    timed_out = True
                    break
                if on_output is not None:
                    fresh = output.read(forwarded, MAX_OUTPUT_BYTES)
                    forwarded += len(fresh)
                    if fresh:
                        on_output(fresh.decode("utf-8", errors="replace"))
                time.sleep(0.05)
        finally:
            if contained is not None:
                contained.end()
            else:
                end_group(process.pid)
                process.wait()
            if home is not None:
                _kill_detached(home)
        if on_output is not None:  # Output written just before the end goes to the caller too.
            while not (cancelled is not None and cancelled.is_set()):
                fresh = output.read(forwarded, MAX_OUTPUT_BYTES)
                if not fresh:
                    break
                forwarded += len(fresh)
                on_output(fresh.decode("utf-8", errors="replace"))
        first = max(0, output.size - MAX_OUTPUT_BYTES)
        text = output.read(first, MAX_OUTPUT_BYTES).decode("utf-8", errors="replace")
    return CommandResult(
        returncode=None if timed_out else process.returncode,
        output=text,
        duration_seconds=time.monotonic() - started,
        timed_out=timed_out,
    )
