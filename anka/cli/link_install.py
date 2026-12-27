# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka link install`: let the system open anka:// links with Anka, after one yes.

Every change is listed first, with the exact file text or registry values, and nothing is written
before the yes. Linux writes a desktop entry and asks xdg-mime to use it; Windows writes the current
user's registry under Software\\Classes\\anka; macOS writes a small app bundle in ~/Applications
that declares the scheme. Nothing here runs on the desktop unless the user says yes.
"""

from __future__ import annotations

import plistlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from anka.cli import link_handler
from anka.cli.language import t
from anka.workspace import atomic_write

BUNDLE = "Anka Link.app"
BUNDLE_ID = "com.anka.code.link"
REG_KEY = "Software\\Classes\\anka"
DESKTOP_DIR = Path(".local") / "share" / "applications"


@dataclass(frozen=True)
class Change:
    where: str  # A file path, or a registry key, shown to the user.
    text: str  # What is written there, shown before the yes.


def program_path(which: Callable[[str], Optional[str]] = shutil.which) -> str:
    """The `anka` command this computer runs; the links call it with `link`."""
    found = which("anka")
    if not found:
        raise ValueError(
            t("The anka command is not on this computer's path, so links cannot name it.")
        )
    return found


def _bundle(home: Path) -> Path:
    return home / "Applications" / BUNDLE


def _applescript(program: str) -> str:
    """The handler macOS calls for an anka:// link. The link is passed as one quoted word."""
    if not program or any(c in program for c in "\n\r\x00"):
        raise ValueError(t("The program to run must be one plain line of text."))
    literal = program.replace("\\", "\\\\").replace('"', '\\"')
    return (
        "on open location theURL\n"
        f'\tdo shell script "exec " & quoted form of "{literal}" & " link " & '
        'quoted form of theURL & " >/dev/null 2>&1 &"\n'
        "end open location\n"
    )


def _plist_keys() -> dict:
    """The keys added to the compiled app's Info.plist: the scheme, and no Dock icon."""
    return {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": "Anka Link",
        "LSUIElement": True,
        "CFBundleURLTypes": [{"CFBundleURLName": "anka", "CFBundleURLSchemes": ["anka"]}],
    }


def _plist_text() -> str:
    return plistlib.dumps(_plist_keys(), fmt=plistlib.FMT_XML).decode("utf-8")


def summary(platform: str) -> str:
    """One plain sentence: what the link setup puts on this computer."""
    if platform == "darwin":
        return t("One small app is put into ~/Applications.")
    if platform == "win32":
        return t("Two keys of the registry are written, for this user only.")
    return t("One desktop entry is written, and xdg-mime is asked to use it.")


def plan(program: str, home: Path, platform: str) -> List[Change]:
    """What `install` would write on this platform, in order."""
    if platform == "darwin":
        bundle = _bundle(home)
        return [
            Change(f"{bundle} (compiled by osacompile from this script)", _applescript(program)),
            Change(str(bundle / "Contents" / "Info.plist"), _plist_text()),
        ]
    if platform == "win32":
        return [
            Change(
                f"HKEY_CURRENT_USER\\{REG_KEY}", 'default "URL:anka Protocol", "URL Protocol" ""'
            ),
            Change(
                f"HKEY_CURRENT_USER\\{REG_KEY}\\shell\\open\\command",
                link_handler.windows_command(program),
            ),
        ]
    desktop = home / DESKTOP_DIR / link_handler.DESKTOP_NAME
    return [
        Change(str(desktop), link_handler.linux_desktop(program)),
        Change("xdg-mime", "default " + link_handler.DESKTOP_NAME + " x-scheme-handler/anka"),
    ]


def _write_app(program: str, home: Path, osa: str, run: Callable = subprocess.run) -> None:
    """Compile the handler into the app with osacompile, then add the scheme to its Info.plist."""
    bundle = _bundle(home)
    if bundle.exists():
        shutil.rmtree(bundle)  # Our own fixed name only; the app is made again from the script.
    bundle.parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="anka-link-"))
    try:
        script = folder / "link.applescript"
        script.write_text(_applescript(program), encoding="utf-8")
        run([osa, "-o", str(bundle), str(script)], check=True, capture_output=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    plist = bundle / "Contents" / "Info.plist"
    keys = plistlib.loads(plist.read_bytes())
    keys.update(_plist_keys())
    atomic_write(plist, plistlib.dumps(keys, fmt=plistlib.FMT_XML))


def install(
    program: str,
    home: Path,
    platform: str,
    ask: Callable[[str], bool],
    *,
    winreg: object = None,
    run: Callable = subprocess.run,
    which: Callable[[str], Optional[str]] = shutil.which,
) -> List[Change]:
    """Write the links after a yes. Returns what was written; a refusal writes nothing."""
    osa = which("osacompile") if platform == "darwin" else None
    if platform == "darwin" and not osa:
        raise ValueError(
            t(
                "osacompile is missing on this Mac, so the link app is not made; nothing was written."
            )
        )
    changes = plan(program, home, platform)
    shown = "\n\n".join(f"{change.where}\n{change.text}" for change in changes)
    if not ask(
        t("Anka will write these, and nothing else:\n\n{changes}\n\nWrite them?", changes=shown)
    ):
        return []
    if platform == "darwin":
        _write_app(program, home, osa)
    elif platform == "win32":
        _write_registry(program, winreg)
    else:
        desktop = home / DESKTOP_DIR / link_handler.DESKTOP_NAME
        desktop.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(desktop, changes[0].text.encode("utf-8"))
        if which("xdg-mime"):
            run(
                ["xdg-mime", "default", link_handler.DESKTOP_NAME, "x-scheme-handler/anka"],
                check=False,
            )
    return changes


def _write_registry(program: str, winreg: object) -> None:
    if winreg is None:
        import winreg as real  # Windows only; tests pass a stand-in.

        winreg = real
    command = link_handler.windows_command(program)
    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY)
    winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:anka Protocol")
    winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    command_key = winreg.CreateKey(key, "shell\\open\\command")
    winreg.SetValueEx(command_key, "", 0, winreg.REG_SZ, command)


def remove(
    home: Path, platform: str, *, winreg: object = None, run: Callable = subprocess.run
) -> List[str]:
    """Take the links back: only the files and keys that `install` writes. Returns what was removed."""
    removed: List[str] = []
    if platform == "darwin":
        bundle = _bundle(home)
        if bundle.exists():
            shutil.rmtree(bundle)
            removed.append(str(bundle))
    elif platform == "win32":
        if winreg is None:
            import winreg as real

            winreg = real
        for sub in ("shell\\open\\command", "shell\\open", "shell"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{REG_KEY}\\{sub}")
            except OSError:
                pass
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_KEY)
            removed.append(f"HKEY_CURRENT_USER\\{REG_KEY}")
        except OSError:
            pass
    else:
        desktop = home / DESKTOP_DIR / link_handler.DESKTOP_NAME
        if desktop.exists():
            desktop.unlink()
            removed.append(str(desktop))
    return removed


def status(home: Path, platform: str, *, winreg: object = None) -> str:
    """Whether the links are there: one plain line."""
    if platform == "darwin":
        there = (_bundle(home) / "Contents" / "Info.plist").exists()
    elif platform == "win32":
        if winreg is None:
            import winreg as real

            winreg = real
        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY).Close()
            there = True
        except OSError:
            there = False
    else:
        there = (home / DESKTOP_DIR / link_handler.DESKTOP_NAME).exists()
    return (
        t("anka:// links are opened by Anka.")
        if there
        else t("anka:// links are not set up for Anka.")
    )
