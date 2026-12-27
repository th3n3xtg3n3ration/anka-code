# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The start entry of Anka Desktop: an icon in the Applications, the app menu or the Start menu.

`anka desktop --install` writes it after a yes, showing every file first; `anka update` rewrites it
when it is already there, so the entry keeps pointing at the new program. Each system gets its own
form: a small app bundle in ~/Applications on macOS, a desktop entry on Linux, and a shortcut in the
Start menu on Windows (made with PowerShell's WScript.Shell after the yes). The picture is the
mascot of the window, drawn here with the standard library, so no image file is shipped.
"""

from __future__ import annotations

import plistlib
import shlex
import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Callable, List, Optional

from anka.cli.language import t
from anka.cli.link_install import Change
from anka.workspace import atomic_write

NAME = "Anka Desktop"
BUNDLE = "Anka Desktop.app"
BUNDLE_ID = "com.anka.code.desktop"
LINUX_FILE = "anka-desktop.desktop"
ICON_LINUX = Path(".local") / "share" / "icons" / "anka.png"
ICON_WINDOWS = Path("AppData") / "Local" / "Anka" / "anka.ico"
SHORTCUT = (
    Path("AppData")
    / "Roaming"
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Anka Desktop.lnk"
)
SIZE = 256

# The mascot of the window (anka/desktop/page/index.html, template "mascot"): 8 by 6 pixels.
# r red, o orange, k dark, c cream, . nothing.
MASCOT = (
    "...rr...",
    ".oooooo.",
    ".okooko.",
    "roorroor",
    ".occcco.",
    "..r..r..",
)
COLORS = {
    "r": (0xD9, 0x43, 0x2F),
    "o": (0xFF, 0x8C, 0x42),
    "k": (0x1B, 0x15, 0x18),
    "c": (0xFF, 0xE8, 0xC7),
}


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def mascot_png(size: int = SIZE) -> bytes:
    """The mascot as a PNG of size by size pixels, on a transparent background."""
    cell = size // 8
    top = (size - cell * len(MASCOT)) // 2
    rows = []
    for y in range(size):
        line = bytearray(b"\x00")  # Filter type: none.
        for x in range(size):
            gy, gx = (y - top) // cell, x // cell
            key = MASCOT[gy][gx] if 0 <= gy < len(MASCOT) and 0 <= (x // cell) < 8 else "."
            if key == ".":
                line += b"\x00\x00\x00\x00"
            else:
                line += bytes(COLORS[key]) + b"\xff"
        rows.append(bytes(line))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + _chunk(b"IEND", b"")
    )


def icns(png: bytes) -> bytes:
    """A macOS icon file with one 256 by 256 picture (type ic08, which holds a PNG)."""
    entry = b"ic08" + struct.pack(">I", 8 + len(png)) + png
    return b"icns" + struct.pack(">I", 8 + len(entry)) + entry


def ico(png: bytes) -> bytes:
    """A Windows icon file with one 256 by 256 picture, stored as PNG (Windows Vista and later)."""
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 6 + 16)
    return header + entry + png


def _quoted(program: str) -> str:
    if not program or any(c in program for c in "\n\r\x00"):
        raise ValueError(t("The program to run must be one plain line of text."))
    return shlex.quote(program)


def summary(platform: str) -> str:
    """One plain sentence: what the start entry puts on this computer."""
    if platform == "darwin":
        return t("One small app is put into ~/Applications.")
    if platform == "win32":
        return t("An icon file is written, and a Start menu shortcut is made.")
    return t("One desktop entry and one icon file are written.")


def plan(program: str, home: Path, platform: str) -> List[Change]:
    """What the entry consists of on this platform, shown before the yes."""
    picture = mascot_png()
    if platform == "darwin":
        bundle = home / "Applications" / BUNDLE
        info = plistlib.dumps(
            {
                "CFBundleName": NAME,
                "CFBundleDisplayName": NAME,
                "CFBundleIdentifier": BUNDLE_ID,
                "CFBundleExecutable": "anka-desktop",
                "CFBundleIconFile": "anka.icns",
                "CFBundlePackageType": "APPL",
                "CFBundleVersion": "1",
                "NSHighResolutionCapable": True,
            },
            fmt=plistlib.FMT_XML,
        ).decode("utf-8")
        return [
            Change(str(bundle / "Contents" / "Info.plist"), info),
            Change(
                str(bundle / "Contents" / "MacOS" / "anka-desktop"),
                f"#!/bin/sh\nexec {_quoted(program)} desktop\n",
            ),
            Change(
                str(bundle / "Contents" / "Resources" / "anka.icns"),
                f"picture, {len(icns(picture))} bytes",
            ),
        ]
    if platform == "win32":
        shortcut = home / SHORTCUT
        icon = home / ICON_WINDOWS
        script = (
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{shortcut}'); "
            "$s.TargetPath = '{target}'; $s.Arguments = 'desktop'; "
            "$s.IconLocation = '{icon}'; $s.Save()"
        ).format(
            shortcut=str(shortcut).replace("'", "''"),
            target=program.replace("'", "''"),
            icon=str(icon).replace("'", "''"),
        )
        return [
            Change(str(icon), f"picture, {len(ico(picture))} bytes"),
            Change(str(shortcut), f"PowerShell: {script}"),
        ]
    desktop = home / ".local" / "share" / "applications" / LINUX_FILE
    icon = home / ICON_LINUX
    entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={NAME}\n"
        f"Exec={_quoted(program)} desktop\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Development;\n"
        "StartupNotify=true\n"
    )
    return [Change(str(desktop), entry), Change(str(icon), f"picture, {len(picture)} bytes")]


def install(
    program: str,
    home: Path,
    platform: str,
    ask: Callable[[str], bool],
    *,
    run: Callable = subprocess.run,
) -> List[Change]:
    """Write the entry after a yes. A refusal writes nothing and returns []."""
    changes = plan(program, home, platform)
    shown = "\n\n".join(f"{change.where}\n{change.text}" for change in changes)
    if not ask(
        t("Anka will write these, and nothing else:\n\n{changes}\n\nWrite them?", changes=shown)
    ):
        return []
    _write(program, home, platform, run)
    return changes


def _write(program: str, home: Path, platform: str, run: Callable) -> None:
    picture = mascot_png()
    if platform == "darwin":
        bundle = home / "Applications" / BUNDLE
        contents = bundle / "Contents"
        (contents / "MacOS").mkdir(parents=True, exist_ok=True)
        (contents / "Resources").mkdir(parents=True, exist_ok=True)
        texts = {change.where: change.text for change in plan(program, home, platform)}
        atomic_write(contents / "Info.plist", texts[str(contents / "Info.plist")].encode("utf-8"))
        launcher = contents / "MacOS" / "anka-desktop"
        atomic_write(launcher, texts[str(launcher)].encode("utf-8"))
        launcher.chmod(0o755)
        atomic_write(contents / "Resources" / "anka.icns", icns(picture))
    elif platform == "win32":
        icon = home / ICON_WINDOWS
        icon.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(icon, ico(picture))
        shortcut = home / SHORTCUT
        shortcut.parent.mkdir(parents=True, exist_ok=True)
        script = [c for c in plan(program, home, platform) if c.where.endswith(".lnk")][0].text
        run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script[len("PowerShell: ") :],
            ],
            check=False,
            capture_output=True,
        )
    else:
        desktop = home / ".local" / "share" / "applications" / LINUX_FILE
        desktop.parent.mkdir(parents=True, exist_ok=True)
        icon = home / ICON_LINUX
        icon.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(icon, picture)
        atomic_write(desktop, plan(program, home, platform)[0].text.encode("utf-8"))


def remove(home: Path, platform: str) -> List[str]:
    """Take the entry back: only the files that `install` writes."""
    if platform == "darwin":
        targets = [home / "Applications" / BUNDLE]
    elif platform == "win32":
        targets = [home / SHORTCUT, home / ICON_WINDOWS]
    else:
        targets = [home / ".local" / "share" / "applications" / LINUX_FILE, home / ICON_LINUX]
    removed = []
    for target in targets:
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(str(target))
        elif target.exists():
            target.unlink()
            removed.append(str(target))
    return removed


def present(home: Path, platform: str) -> bool:
    if platform == "darwin":
        return (home / "Applications" / BUNDLE / "Contents" / "Info.plist").exists()
    if platform == "win32":
        return (home / SHORTCUT).exists()
    return (home / ".local" / "share" / "applications" / LINUX_FILE).exists()


def refresh(program: str, home: Path, platform: str, run: Callable = subprocess.run) -> bool:
    """After an update: rewrite the entry if it is there, so it starts the new program. Returns that."""
    if not present(home, platform):
        return False
    _write(program, home, platform, run)
    return True


def program_path(which: Callable[[str], Optional[str]] = shutil.which) -> str:
    """The `anka` command this computer runs, which the entry starts with `desktop`."""
    from anka.cli.link_install import program_path as found

    return found(which)


def status(home: Path, platform: str) -> str:
    if present(home, platform):
        return t("Anka Desktop has a start entry.")
    return t("Anka Desktop has no start entry yet.")
