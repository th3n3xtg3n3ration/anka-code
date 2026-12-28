# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka's own pointer on the desktop: a see-through window that glides to what it presses.

It is a small helper process of its own, so that the console stays free: the console writes one
JSON line per step to the helper's input, and the helper draws. The window takes no click and no
focus, and it is always on top. The helper ends when its input closes, which happens when the run
ends and when the console dies. The user's own mouse is not moved by it.

The helper needs AppKit (the desktop extra brings it through pywebview on macOS). Without it, one
sentence says that the pointer is not shown, and the acts go on without it.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from typing import IO, Any, Callable, Dict, List, Optional, Tuple

from anka.cli.language import t
from anka.own_process import module_command

GLIDE_STEPS = 12
GLIDE_PAUSE = 0.015
RING_SECONDS = 0.6
NAME_CUT = 80
END_WAIT = 2.0


def steps(
    x0: float, y0: float, x1: float, y1: float, count: int = GLIDE_STEPS
) -> List[Tuple[float, float]]:
    """The points of a glide, the last one the target."""
    count = max(1, count)
    return [(x0 + (x1 - x0) * i / count, y0 + (y1 - y0) * i / count) for i in range(1, count + 1)]


def line(op: str, **fields: Any) -> str:
    """One step for the helper: a JSON line; a name is cut so that a long one stays a label."""
    if "name" in fields:
        fields["name"] = " ".join(str(fields["name"]).split())[:NAME_CUT]
    return json.dumps({"op": op, **fields}, ensure_ascii=False) + "\n"


def available() -> str:
    """Empty when the pointer can be shown here; otherwise one plain sentence why not."""
    if sys.platform != "darwin":
        return t("The pointer is not shown: Anka's pointer is for macOS only, for now.")
    if importlib.util.find_spec("AppKit") is None or importlib.util.find_spec("objc") is None:
        return t("The pointer is not shown: the desktop extra (pywebview) is needed to see it.")
    return ""


class Pointer:
    """Anka's pointer during one run: the helper, and the steps sent to it."""

    def __init__(
        self,
        reduced: bool = False,
        spawn: Optional[Callable[[], Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # With reduced motion the pointer jumps and does not glide.
        self.reduced = reduced
        self.spawn = spawn or _spawn
        self.sleep = sleep
        self.proc: Any = None
        self.note = ""
        # Where the pointer is now: a glide starts from here.
        self.at: Tuple[float, float] = (0.0, 0.0)

    def start(self) -> bool:
        """Starts the helper; False, with the reason in note, when the pointer cannot be shown."""
        why = available()
        if why:
            self.note = why
            return False
        self.proc = self.spawn()
        return True

    def _send(self, text: str) -> None:
        if self.proc is None or self.proc.stdin is None:
            return
        try:
            self.proc.stdin.write(text)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.proc = None  # The helper has gone; the acts go on without a pointer.

    def glide(self, x: float, y: float, name: str = "") -> None:
        """Moves the pointer to the place, along a short path, and labels it with the name."""
        if self.proc is None:
            return
        if self.reduced:
            self._send(line("move", x=x, y=y, name=name))
        else:
            for px, py in steps(self.at[0], self.at[1], x, y):
                self._send(line("move", x=px, y=py, name=name))
                self.sleep(GLIDE_PAUSE)
        self.at = (x, y)

    def ring(self, x: float, y: float) -> None:
        """A ring where the pointer has pressed, for a moment."""
        self._send(line("ring", x=x, y=y, seconds=RING_SECONDS))
        self.at = (x, y)

    def end(self) -> None:
        """The run is over: the helper is asked to quit, then ended if it does not."""
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.write(line("quit"))
                proc.stdin.close()
            proc.wait(timeout=END_WAIT)
        except Exception:  # The helper is ended however it went.
            proc.kill()


def _spawn() -> subprocess.Popen:
    """The helper process: this module run as a program, its input a pipe that closes with the run."""
    return subprocess.Popen(
        module_command("anka.agent.desk_pointer", "--helper"),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )


def reduced_motion() -> bool:
    """Whether the system asks for less motion. Only read; a value that cannot be read means no."""
    try:
        result = subprocess.run(
            ["/usr/bin/defaults", "read", "com.apple.universalaccess", "reduceMotion"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.strip() == "1"


def _helper(stdin: IO[str]) -> None:  # pragma: no cover - runs only in a helper with AppKit
    """The helper: a see-through window that draws the pointer and a ring; it reads steps from stdin.

    The window ignores the mouse and never becomes the key window, so it takes no click and no focus.
    """
    import queue
    import threading

    from AppKit import (  # type: ignore[import-not-found]
        NSApplication,
        NSApplicationActivationPolicyAccessory,
        NSBackingStoreBuffered,
        NSColor,
        NSFloatingWindowLevel,
        NSScreen,
        NSView,
        NSWindow,
        NSWindowStyleMaskBorderless,
    )
    from PyObjCTools import AppHelper  # type: ignore[import-not-found]

    pending: "queue.Queue[Dict[str, Any]]" = queue.Queue()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    screen = NSScreen.mainScreen().frame()
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        screen, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False
    )
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setIgnoresMouseEvents_(True)  # Takes no click.
    window.setLevel_(NSFloatingWindowLevel)  # Always on top.
    state: Dict[str, Any] = {"x": 0.0, "y": 0.0, "name": "", "ring": None}

    class PointerView(NSView):  # Draws the pointer, its name, and the ring of a press.
        def isOpaque(self):
            return False

        def drawRect_(self, rect):
            NSColor.systemBlueColor().set()
            x, y = state["x"], screen.size.height - state["y"]  # The screen's y goes up.
            from AppKit import NSBezierPath  # type: ignore[import-not-found]

            NSBezierPath.bezierPathWithOvalInRect_(((x - 6, y - 6), (12, 12))).fill()
            if state["ring"] is not None:
                NSColor.systemOrangeColor().set()
                NSBezierPath.bezierPathWithOvalInRect_(((x - 18, y - 18), (36, 36))).stroke()

    view = PointerView.alloc().initWithFrame_(screen)
    window.setContentView_(view)
    window.orderFrontRegardless()

    def drain() -> None:
        moved = False
        while True:
            try:
                step = pending.get_nowait()
            except queue.Empty:
                break
            if step["op"] == "quit":
                AppHelper.stopEventLoop()
                return
            if step["op"] == "move":
                state.update(x=float(step["x"]), y=float(step["y"]), name=step.get("name", ""))
                moved = True
            if step["op"] == "ring":
                state["ring"] = (float(step["x"]), float(step["y"]))
                state.update(x=float(step["x"]), y=float(step["y"]))
                moved = True
        if moved:
            view.setNeedsDisplay_(True)

    def reader() -> None:
        # The input closing is the run ending, or the console dying: the helper ends then too.
        for text in stdin:
            try:
                pending.put(json.loads(text))
            except ValueError:
                continue
            AppHelper.callAfter(drain)
        AppHelper.callAfter(AppHelper.stopEventLoop)

    threading.Thread(target=reader, daemon=True).start()
    AppHelper.runConsoleEventLoop(installInterrupt=False)


if __name__ == "__main__" and "--helper" in sys.argv:  # pragma: no cover
    _helper(sys.stdin)
