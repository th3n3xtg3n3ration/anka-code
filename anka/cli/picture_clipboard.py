# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Put an answer's picture on the clipboard with the system's own tools; no new dependency.

macOS renders the picture with ``qlmanage`` and puts the PNG on the clipboard with ``osascript``.
Linux renders with ``rsvg-convert`` or ``convert`` and copies with ``wl-copy`` or ``xclip``.
Windows has no tool here that renders a picture, so it returns False and the caller keeps the file.
Every tool is run with its arguments as a list, never through a shell.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Optional

TIMEOUT_SECONDS = 30
MAC_RENDERER_USABLE = False
Run = Callable[..., "subprocess.CompletedProcess[bytes]"]


def _run(arguments: List[str], run: Run) -> bool:
    try:
        done = run(arguments, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _png_mac(svg: Path, folder: Path, run: Run) -> Optional[Path]:
    # qlmanage draws an SVG on a square and at a scale that cuts or shrinks it, so the picture
    # is not put on the clipboard on macOS; the caller keeps the file there.
    if not MAC_RENDERER_USABLE:
        return None
    if shutil.which("qlmanage") is None:
        return None
    if not _run(["qlmanage", "-t", "-s", "1600", "-o", str(folder), str(svg)], run):
        return None
    made = folder / f"{svg.name}.png"
    return made if made.is_file() else None


def _png_linux(svg: Path, folder: Path, run: Run) -> Optional[Path]:
    made = folder / "answer.png"
    if shutil.which("rsvg-convert") and _run(["rsvg-convert", "-o", str(made), str(svg)], run):
        return made if made.is_file() else None
    if shutil.which("convert") and _run(["convert", str(svg), str(made)], run):
        return made if made.is_file() else None
    return None


def copy_picture(svg_text: str, run: Run = subprocess.run, platform: str = sys.platform) -> bool:
    """True when the picture is on the clipboard; False when no tool could do it."""
    with tempfile.TemporaryDirectory(prefix="anka-picture-") as name:
        folder = Path(name)
        svg = folder / "answer.svg"
        svg.write_text(svg_text, encoding="utf-8")
        if platform == "darwin":
            png = _png_mac(svg, folder, run)
            if png is None:
                return False
            script = [
                "on run argv",
                "set the clipboard to (read (POSIX file (item 1 of argv)) as «class PNGf»)",
                "end run",
            ]
            arguments = ["osascript"]
            for line in script:
                arguments += ["-e", line]
            return _run([*arguments, str(png)], run)
        if platform.startswith("linux"):
            png = _png_linux(svg, folder, run)
            if png is None:
                return False
            if shutil.which("wl-copy"):
                return _run_with_input(["wl-copy", "--type", "image/png"], png, run)
            if shutil.which("xclip"):
                return _run(
                    ["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(png)], run
                )
        return False


def _run_with_input(arguments: List[str], path: Path, run: Run) -> bool:
    try:
        with path.open("rb") as source:
            done = run(
                arguments, stdin=source, capture_output=True, timeout=TIMEOUT_SECONDS, check=False
            )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0
