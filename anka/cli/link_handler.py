# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files that let the system open anka:// links with `anka link`, written into a folder the user picks.

Nothing here installs anything: the user copies the Linux desktop entry into their own folder, or
double-clicks the Windows registry file, and the system then asks them about it. A macOS app that
receives link events needs a compiled bundle, so it is not written here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict

from anka.cli.language import t
from anka.workspace import atomic_write

# The command must be this program with no other words; a path with spaces is quoted.
MAX_COMMAND = 300
DESKTOP_NAME = "anka-link.desktop"
REGISTRY_NAME = "anka-link.reg"


def _command(program: str) -> str:
    program = program.strip()
    if not program or len(program) > MAX_COMMAND or any(c in program for c in "\n\r\x00"):
        raise ValueError(t("The program to run must be one plain line of text."))
    return program


def linux_desktop(program: str) -> str:
    """A desktop entry that tells the desktop to hand anka:// links to `anka link`."""
    quoted = '"' + _command(program).replace('"', '\\"') + '"'
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Anka Code (link)\n"
        f"Exec={quoted} link %u\n"
        "NoDisplay=true\n"
        "Terminal=true\n"
        "MimeType=x-scheme-handler/anka;\n"
    )


def windows_command(program: str) -> str:
    """The command Windows runs for an anka:// link: the program, `link`, and the link itself."""
    return f'"{_command(program)}" link "%1"'


def windows_registry(program: str) -> str:
    """A registry file for the current user only; it needs a double click and a yes from the user."""
    value = _command(program).replace("\\", "\\\\").replace('"', '\\"')
    return "\r\n".join(
        [
            "Windows Registry Editor Version 5.00",
            "",
            "[HKEY_CURRENT_USER\\Software\\Classes\\anka]",
            '@="URL:anka Protocol"',
            '"URL Protocol"=""',
            "",
            "[HKEY_CURRENT_USER\\Software\\Classes\\anka\\shell\\open\\command]",
            f'@="\\"{value}\\" link \\"%1\\""',
            "",
        ]
    )


def write_files(folder: Path, program: str) -> Dict[str, Path]:
    """Write both files into ``folder``, which must exist. Nothing else is touched."""
    if not folder.is_dir():
        raise ValueError(t("The folder for the link files must exist: {path}", path=folder))
    written = {}
    desktop = folder / DESKTOP_NAME
    atomic_write(desktop, linux_desktop(program).encode("utf-8"))  # Never half a file.
    os.chmod(desktop, 0o644)
    written["linux"] = desktop
    registry = folder / REGISTRY_NAME
    atomic_write(registry, windows_registry(program).encode("utf-8"))
    written["windows"] = registry
    return written
