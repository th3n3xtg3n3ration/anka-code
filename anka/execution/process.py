# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What differs between operating systems when running commands."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

WINDOWS = os.name == "nt"
# Keep a Ctrl+C in the console from reaching the command, and no window from opening.
NEW_GROUP: Dict[str, Any] = (
    {"creationflags": 0x00000200 | 0x08000000} if WINDOWS else {"start_new_session": True}
)
# For reading a project. Its .git can come from a stranger, in an unpacked archive, and name
# programs that Git starts with the user's rights even for a list of files.
GIT = ("git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")


@lru_cache(maxsize=1)
def git_bash() -> Optional[str]:
    """Find the shell that comes with Git for Windows; WSL's bash sees other paths."""
    git = shutil.which("git")
    if git and not Path(git).is_absolute():
        git = None  # Windows also looks in the current folder, which is the project.
    for folder in Path(git).resolve().parents if git else []:
        for relative in ("bin/bash.exe", "usr/bin/bash.exe"):
            if (folder / relative).is_file():
                return str(folder / relative)
    return None


def shell_command(command: str) -> List[str]:
    """Return how to run a line of shell."""
    if not WINDOWS:
        return ["/bin/sh", "-c", command]
    bash = git_bash()
    if bash:
        return [bash, "-c", command]
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]


def shell_join(arguments: Sequence[str]) -> str:
    """The arguments as one line for `shell_command`. PowerShell starts a quoted program only
    after "&", and doubles a single quote inside single quotes."""
    if WINDOWS and not git_bash():
        return "& " + " ".join("'" + item.replace("'", "''") + "'" for item in arguments)
    return shlex.join(arguments)


def shell_name() -> str:
    if not WINDOWS:
        return "sh"
    return "bash (Git for Windows)" if git_bash() else "PowerShell"


# Windows: a job holds a process and whatever it starts, even after it has ended itself.
_JOBS: Dict[int, int] = {}


def watch_group(pid: int) -> None:
    """Call this right after starting a process with NEW_GROUP."""
    if not WINDOWS:
        return
    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    if job:
        _ends_with_us(kernel, job)
    process = kernel.OpenProcess(0x0101, False, pid)  # May be put into a job, and ended.
    if job and process and kernel.AssignProcessToJobObject(job, process):
        _JOBS[pid] = job
    elif job:
        kernel.CloseHandle(job)
    if process:
        kernel.CloseHandle(process)


def _ends_with_us(kernel: Any, job: int) -> None:
    """The system ends what is in the job when its last handle closes: also when Anka is killed."""
    import ctypes

    from anka.execution.winbox import _Limits

    limits = _Limits()
    limits.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))


def _kernel() -> Any:
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    for name in ("CreateJobObjectW", "OpenProcess"):
        getattr(kernel, name).restype = ctypes.c_void_p
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    return kernel


def end_group(pid: int, force: bool = True) -> None:
    """End a process started with NEW_GROUP, and everything it started."""
    if WINDOWS:
        job = _JOBS.pop(pid, None)
        if job is not None:
            kernel = _kernel()
            kernel.TerminateJobObject(job, 1)
            kernel.CloseHandle(job)
            return
        command = ["taskkill", "/T", "/F", "/PID", str(pid)]
        subprocess.run(command, capture_output=True, check=False)
        return
    try:
        os.killpg(pid, signal.SIGKILL if force else signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


@contextmanager
def ends_with_us(pid: int, folder: str) -> Iterator[None]:
    """End a group, and remove its folder, also when Anka itself is killed; on Windows a job does.

    A shell waits on a pipe that only this process holds. The pipe closes when Anka is gone.
    """
    if WINDOWS:
        yield
        return
    # Not "kill -KILL --": the shell of Debian and Ubuntu takes the "--" for a process.
    script = 'read -r _; kill -s KILL -- "-$1"; sleep 1; rm -rf -- "$2"'
    guard = subprocess.Popen(
        ["/bin/sh", "-c", script, "anka-guard", str(pid), folder],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        yield
    finally:
        guard.kill()  # Before the pipe closes: the caller ends the group itself.
        guard.wait()
        if guard.stdin is not None:
            guard.stdin.close()


def link_folder(link: Path, target: Path) -> None:
    """Make another folder appear here, without copying it."""
    if WINDOWS:  # Symbolic links need special rights there; junctions do not.
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    link.symlink_to(target)


class OutputFile:
    """What a command prints, readable while it runs.

    A file rather than a pipe: a detached grandchild cannot keep us waiting. Reading
    goes through a handle of its own, because the command shares the other's position.
    """

    def __init__(self) -> None:
        handle, self._name = tempfile.mkstemp(prefix="anka-output-")
        self.target = os.fdopen(handle, "wb")
        self._source = open(self._name, "rb")
        if not WINDOWS:
            os.unlink(self._name)

    @property
    def size(self) -> int:
        return os.fstat(self._source.fileno()).st_size

    def read(self, start: int, limit: int) -> bytes:
        self._source.seek(start)
        return self._source.read(limit)

    def close(self) -> None:
        self.target.close()
        self._source.close()
        if WINDOWS:
            try:
                os.unlink(self._name)
            except OSError:  # Something the command started still has it open.
                pass


def pid_alive(pid: int) -> bool:
    """Whether a process with this number runs, whoever it belongs to."""
    if pid <= 0:
        return False
    if os.name == "nt":  # Signal 0 would be a console event there, so ask the system instead.
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:  # Error 5: it runs, but belongs to someone else.
            return ctypes.get_last_error() == 5  # type: ignore[attr-defined]
        # A process that has ended can still be opened while another one holds it.
        code = ctypes.c_ulong(0)
        known = kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return not known or code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True
