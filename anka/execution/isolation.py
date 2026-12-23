"""Operating-system isolation for running generated code.

Commands may read the system but can write only inside one scratch directory,
have no network, and cannot read common credential stores. When the platform
offers no such mechanism, callers must not run generated code at all.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from anka.workspace import config_root

MAX_OUTPUT_BYTES = 200_000
MAX_FILE_BYTES = 1024 * 1024 * 1024
SECRET_PATHS = (
    ".anka",
    ".aws",
    ".azure",
    ".claude",
    ".claude.json",
    ".config/gcloud",
    ".config/gh",
    ".docker",
    ".gnupg",
    ".kube",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".ssh",
    ".git-credentials",
    "Library/Keychains",
    "Library/Application Support",
    "Library/Cookies",
)


@dataclass
class CommandResult:
    """Outcome of one isolated command."""

    returncode: Optional[int]
    output: str
    duration_seconds: float
    timed_out: bool = False


def _secret_paths() -> List[Path]:
    paths = [Path.home() / relative for relative in SECRET_PATHS]
    paths.append(config_root())
    return [path.resolve() for path in paths if path.exists()]


def _quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _macos_wrapper(scratch: Path) -> List[str]:
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny file-write*)",
        f"(allow file-write* (subpath {_quote(scratch)}))",
        '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper"))',
        "(deny mach-lookup"
        ' (global-name "com.apple.SecurityServer")'
        ' (global-name "com.apple.securityd")'
        ' (global-name "com.apple.securityd.xpc"))',
        # LaunchServices and Apple Events would let code act outside the sandbox.
        "(deny appleevent-send)",
        "(deny lsopen)",
    ]
    rules.extend(f"(deny file-read* (subpath {_quote(path)}))" for path in _secret_paths())
    return ["/usr/bin/sandbox-exec", "-p", "\n".join(rules)]


def _linux_wrapper(scratch: Path) -> List[str]:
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
    return [*wrapper, "--bind", str(scratch), str(scratch)]


def _wrapper(scratch: Path) -> Optional[List[str]]:
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        return _macos_wrapper(scratch)
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        return _linux_wrapper(scratch)
    return None


@lru_cache(maxsize=1)
def isolation_available() -> bool:
    """Probe the sandbox once; an installed but unusable one does not count."""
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


def _kill_detached(home: Path) -> None:
    """Stop daemons that left the process group, found by their unique HOME.

    Linux needs no equivalent: its PID namespace dies with the command.
    """
    if sys.platform != "darwin":
        return
    listing = subprocess.run(["/bin/ps", "-xEwwo", "pid=,command="], capture_output=True)
    marker = f"HOME={home}".encode("utf-8")
    for line in listing.stdout.splitlines():
        if marker in line.split():
            try:
                os.kill(int(line.split(None, 1)[0]), signal.SIGKILL)
            except (ProcessLookupError, PermissionError, ValueError):
                pass


def run_isolated(
    command: Sequence[str],
    cwd: Path,
    scratch: Path,
    timeout_seconds: float,
    extra_env: Optional[Dict[str, str]] = None,
    cancelled: Optional[threading.Event] = None,
) -> CommandResult:
    """Run one command inside the sandbox with a scrubbed environment."""
    scratch = scratch.resolve()
    wrapper = _wrapper(scratch)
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
    cpu_seconds = max(1, int(timeout_seconds))
    limits = f'ulimit -t {cpu_seconds}; ulimit -f {MAX_FILE_BYTES // 512}; exec "$@"'
    started = time.monotonic()
    timed_out = False
    # A file rather than a pipe: a detached grandchild cannot keep us waiting.
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            [*wrapper, "/bin/sh", "-c", limits, "sh", *command],
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled.is_set():
                    raise RuntimeError("Validation was cancelled")
                if time.monotonic() - started >= timeout_seconds:
                    timed_out = True
                    break
                time.sleep(0.05)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            process.wait()
            _kill_detached(home)
        size = output.seek(0, os.SEEK_END)
        output.seek(max(0, size - MAX_OUTPUT_BYTES))
        text = output.read().decode("utf-8", errors="replace")
    return CommandResult(
        returncode=None if timed_out else process.returncode,
        output=text,
        duration_seconds=time.monotonic() - started,
        timed_out=timed_out,
    )
