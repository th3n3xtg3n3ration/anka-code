# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Run a command as a new user without administrator rights, on a Windows machine of GitHub.

Everybody there is an administrator, and people are not. The user gets a Python of their own, as
the installer from python.org makes it, and a copy of this repository. Never for a real computer.

    python tools/as_normal_user.py -m pytest tests/unit/test_winbox.py
"""

from __future__ import annotations

import ctypes
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "ankatest"
SECONDS = 8 * 60


def prepare(repository: Path, arguments: list) -> int:
    """As that user: copy what is theirs, say who they are, and run the command."""
    if ctypes.windll.shell32.IsUserAnAdmin():
        print("This user is an administrator")
        return 1
    print(subprocess.run(["whoami", "/groups"], capture_output=True, text=True).stdout[-300:])
    python = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Python" / "Python3"
    shutil.copytree(sys.base_prefix, python)
    own = Path.home() / "anka"
    shutil.copytree(repository, own)
    env = {**os.environ, "PYTHONPATH": str(own), "PYTHONUTF8": "1"}
    env["ANKA_TEST_SANDBOX"] = "1"  # Fails, rather than skips, where the sandbox does not work.
    env["PATH"] = os.pathsep.join([str(python), str(python / "Scripts"), env["PATH"]])
    return subprocess.run([str(python / "python.exe"), *arguments], cwd=own, env=env).returncode


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("Only for GitHub's machines: it makes a user")
        return 2
    password = "Aa1!" + secrets.token_urlsafe(24)
    made = subprocess.run(
        [
            "pwsh",
            "-NoProfile",
            "-Command",
            "$p = ConvertTo-SecureString $env:NEW_WORD -AsPlainText -Force;"
            f"New-LocalUser -Name {NAME} -Password $p | Out-Null;"
            f"Add-LocalGroupMember -SID S-1-5-32-545 -Member {NAME}",
        ],
        env={**os.environ, "NEW_WORD": password},
    )
    if made.returncode:
        return made.returncode
    public = Path(os.environ["PUBLIC"]) / "anka"
    source = Path(__file__).resolve().parent.parent
    shutil.copytree(source, public, ignore=shutil.ignore_patterns(".git", "node_modules"))
    output = public / "output.txt"
    output.write_text("")
    subprocess.run(["icacls", str(output), "/grant", "*S-1-5-32-545:M"], check=True)
    inner = [sys.executable, str(public / "tools" / "as_normal_user.py"), "--inside", *sys.argv[1:]]
    line = f'cmd /s /c "{subprocess.list2cmdline(inner)} > "{output}" 2>&1"'

    from anka.execution import winbox

    info, process = winbox._StartupInfo(), winbox._ProcessInformation()
    info.cb = ctypes.sizeof(info) - ctypes.sizeof(ctypes.c_void_p)
    text = ctypes.c_wchar_p
    if not ctypes.WinDLL("advapi32", use_last_error=True).CreateProcessWithLogonW(
        text(NAME), text("."), text(password), 1, None, ctypes.create_unicode_buffer(line),
        0x08000000 | 0x400, None, text(str(public)), ctypes.byref(info), ctypes.byref(process),
    ):  # fmt: skip
        raise ctypes.WinError(ctypes.get_last_error())
    kernel, code = winbox._dll("kernel32"), ctypes.c_uint32()
    kernel.WaitForSingleObject(process.hProcess, SECONDS * 1000)
    kernel.GetExitCodeProcess(process.hProcess, ctypes.byref(code))
    print(output.read_text(encoding="utf-8", errors="replace"))
    return code.value


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["--inside"]:
        sys.exit(prepare(Path(__file__).resolve().parent.parent, sys.argv[2:]))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sys.exit(main())
