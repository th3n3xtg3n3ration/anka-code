# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka's own hand on a page: it moves, hovers, presses, drags, scrolls and types keys.

Every act is a real input event of the browser (Input.dispatchMouseEvent and dispatchKeyEvent),
never a call of the page's own click. Before a press the element is brought into view, must
stand still, and must be the thing under the point; if something covers it, the act says what
covers it instead of pressing the cover. The pointer moves along a short path, so that menus
which open on hover open, and an act tells what it did (kind, place, element, time) to the sink,
which is how the user sees it. The user's own mouse is never moved.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from anka.agent.devtools import DevTools

# Steps of a move: a short path, so that a hover menu sees the pointer cross its trigger.
MOVE_STEPS = 8
MOVE_PAUSE = 0.012
HOVER_SECONDS = 0.4
HOLD_LIMIT = 5.0
STILL_SECONDS = 0.3
STILL_LIMIT = 3.0
WHEEL_STEP = 300
WHEEL_LIMIT = 12
# Modifier bits of the browser: Alt 1, Ctrl 2, Meta 4, Shift 8.
MODIFIERS = {"alt": 1, "ctrl": 2, "meta": 4, "shift": 8}
KEYS = {
    "Enter": ("Enter", 13, "\r"),
    "Tab": ("Tab", 9, ""),
    "Escape": ("Escape", 27, ""),
    "Space": (" ", 32, " "),
    "Backspace": ("Backspace", 8, ""),
    "Delete": ("Delete", 46, ""),
    "ArrowUp": ("ArrowUp", 38, ""),
    "ArrowDown": ("ArrowDown", 40, ""),
    "ArrowLeft": ("ArrowLeft", 37, ""),
    "ArrowRight": ("ArrowRight", 39, ""),
    "Esc": ("Escape", 27, ""),
}


def known_key(name: str) -> bool:
    """Whether Hand.key can press this name: one key, or modifiers and a key, such as "ctrl+k"."""
    parts = [part.strip() for part in name.split("+") if part.strip()]
    if not parts or any(word.lower() not in MODIFIERS for word in parts[:-1]):
        return False
    last = parts[-1]
    return last in KEYS or (len(last) == 1 and last.isalnum())


# Runs in the page: where a selected element is, whether it is in view, and what covers it.
# Nothing of the page is changed; the element is only scrolled into view.
LOCATE = r"""(selector) => {
  const resolve = (text) => {
    const m = /^\[data-anka-play="(\d+)"\]$/.exec(text);
    if (m && window.__ankaRefs) return window.__ankaRefs[Number(m[1])] || null;
    return document.querySelector(text);
  };
  let dx = 0;
  let dy = 0;
  const offset = (el) => {
    let win = el.ownerDocument.defaultView;
    while (win && win !== window.top && win.frameElement) {
      const frame = win.frameElement;
      const at = frame.getBoundingClientRect();
      dx += at.left + frame.clientLeft;
      dy += at.top + frame.clientTop;
      win = win.parent;
    }
  };
  const el = resolve(selector);
  if (!el || !el.isConnected) return null;
  el.scrollIntoView({ block: 'center', inline: 'center' });
  offset(el);
  // An inline element that wraps has several boxes; the first is where a person would see it.
  const rects = el.getClientRects();
  const box = rects.length ? rects[0] : el.getBoundingClientRect();
  const ix = box.left + box.width / 2;
  const iy = box.top + box.height / 2;
  const x = dx + ix;
  const y = dy + iy;
  const sized = box.width > 0 && box.height > 0;
  const hit = (px, py) => {
    const top = el.ownerDocument.elementFromPoint(px, py);
    if (!top || top === el || el.contains(top) || top.contains(el)) return '';
    return top.tagName.toLowerCase() + (top.id ? '#' + top.id : '');
  };
  // Covered at the middle or at a second point of it: a cover over one part is a cover.
  const cover = sized ? (hit(ix, iy) || hit(box.left + box.width * 0.25, box.top + box.height * 0.25)) : '';
  const view = x >= 0 && y >= 0 && x <= window.innerWidth && y <= window.innerHeight;
  const name = (el.getAttribute('aria-label') || el.innerText || el.textContent || '')
    .replace(/\\s+/g, ' ').trim().slice(0, 160);
  return { x: x, y: y, width: box.width, height: box.height, sized: sized, cover: cover, name: name, view: view,
    moved: typeof window.__ankaMoved === 'number' ? performance.now() - window.__ankaMoved : 1e9 };
}"""

# Runs in the page: the viewport test of a scroll step, and the scroll of one wheel step.
VISIBLE = r"""(selector) => {
  const resolve = (text) => {
    const m = /^\[data-anka-play="(\d+)"\]$/.exec(text);
    if (m && window.__ankaRefs) return window.__ankaRefs[Number(m[1])] || null;
    return document.querySelector(text);
  };
  let dx = 0;
  let dy = 0;
  const offset = (el) => {
    let win = el.ownerDocument.defaultView;
    while (win && win !== window.top && win.frameElement) {
      const frame = win.frameElement;
      const at = frame.getBoundingClientRect();
      dx += at.left + frame.clientLeft;
      dy += at.top + frame.clientTop;
      win = win.parent;
    }
  };
  const el = resolve(selector);
  if (!el) return null;
  offset(el);
  const box = el.getBoundingClientRect();
  return { top: box.top + dy, bottom: box.bottom + dy, left: box.left + dx, right: box.right + dx, width: box.width,
    vw: window.innerWidth, vh: window.innerHeight };
}"""


class Blocked(Exception):
    """An act that the page does not allow right now; the text says why, for the model."""


@dataclass
class Spot:
    """Where an element is, on the page as it is now."""

    x: float
    y: float
    width: float
    height: float
    name: str
    cover: str
    view: bool = True


def path_points(
    x0: float, y0: float, x1: float, y1: float, steps: int = MOVE_STEPS
) -> List[Tuple[float, float]]:
    """The points of a straight path from one place to another, the last one the target."""
    steps = max(1, steps)
    return [(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps) for i in range(1, steps + 1)]


class Hand:
    """Anka's pointer on one page: where it is, and what its acts did."""

    def __init__(
        self,
        client: DevTools,
        sink: Optional[Callable[[Dict[str, Any]], None]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client = client
        self.sink = sink
        self.clock = clock
        self.x = 0.0
        self.y = 0.0

    # Helpers ------------------------------------------------------------

    def _mouse(
        self, kind: str, x: float, y: float, button: str = "none", clicks: int = 0, buttons: int = 0
    ) -> None:
        params: Dict[str, Any] = {
            "type": kind,
            "x": x,
            "y": y,
            "button": button,
            "buttons": buttons,
        }
        if clicks:
            params["clickCount"] = clicks
        self.client.call("Input.dispatchMouseEvent", params)

    def _emit(
        self,
        kind: str,
        x: float,
        y: float,
        width: float,
        height: float,
        name: str,
        text: str = "",
        **more: float,
    ) -> None:
        if self.sink is not None:
            self.sink(
                {
                    "kind": kind,
                    "x": round(x),
                    "y": round(y),
                    "width": round(width),
                    "height": round(height),
                    "name": name,
                    "text": text,
                    "at": self.clock(),
                    **more,
                }
            )

    def _move(self, x: float, y: float, buttons: int = 0) -> None:
        """Walk to the point along a short path, so that what opens on hover opens."""
        for px, py in path_points(self.x, self.y, x, y):
            self._mouse("mouseMoved", px, py, buttons=buttons)
            self.client.pump(MOVE_PAUSE)
        self.x, self.y = x, y

    def locate(self, selector: str) -> Spot:
        """The element, in view and standing still; Blocked when it is not there or is covered."""
        spot = self._spot(selector)
        if spot is None:
            raise Blocked("no element is at {}".format(selector))
        if not spot.width or not spot.height:
            raise Blocked(f"{spot.name or selector} has no size on the page, so nobody can see it")
        if spot.cover:
            raise Blocked(
                f"{spot.name or selector} is covered by {spot.cover}. Close that first, or say which element to use"
            )
        return spot

    def _spot(self, selector: str) -> Optional[Spot]:
        """The element as it is once the page has been still for a moment, or as it is at the limit."""
        expression = f"({LOCATE})({json.dumps(selector)})"
        until = self.clock() + STILL_LIMIT
        data: Any = None
        while True:
            raw = self.client.call(
                "Runtime.evaluate", {"expression": expression, "returnByValue": True}
            )
            data = (raw.get("result") or {}).get("value")
            if not isinstance(data, dict):
                return None
            moved = data.get("moved")
            if isinstance(moved, (int, float)) and moved >= STILL_SECONDS * 1000:
                break
            if self.clock() >= until:
                break  # A page that never rests is acted on as it is; the limit says so.
            self.client.pump(0.05)
        return Spot(
            data["x"],
            data["y"],
            data["width"],
            data["height"],
            str(data.get("name", "")),
            str(data.get("cover", "")),
            bool(data.get("view", True)),
        )

    # Acts ---------------------------------------------------------------

    def hover(self, selector: str) -> Spot:
        spot = self.locate(selector)
        self._move(spot.x, spot.y)
        self.client.pump(HOVER_SECONDS)
        self._emit("hover", spot.x, spot.y, spot.width, spot.height, spot.name)
        return spot

    def click(self, selector: str, button: str = "left", clicks: int = 1) -> Spot:
        """One press and release (or two for a double click), with a real mouse."""
        spot = self.locate(selector)
        self._move(spot.x, spot.y)
        # The walk may have opened a menu over the thing: it is looked for again before any press.
        spot = self.locate(selector)
        kind = {"left": "left", "right": "right"}.get(button, "left")
        for count in range(1, clicks + 1):
            self._mouse("mousePressed", spot.x, spot.y, kind, count, 1 if kind == "left" else 2)
            self._mouse("mouseReleased", spot.x, spot.y, kind, count, 0)
        label = (
            {1: "click", 2: "double_click"}.get(clicks, "click")
            if kind == "left"
            else "right_click"
        )
        self._emit(label, spot.x, spot.y, spot.width, spot.height, spot.name)
        return spot

    def double_click(self, selector: str) -> Spot:
        return self.click(selector, clicks=2)

    def right_click(self, selector: str) -> Spot:
        return self.click(selector, button="right")

    def hold(self, selector: str, seconds: float) -> Spot:
        """Press and keep pressed for a while, then let go."""
        spot = self.locate(selector)
        self._move(spot.x, spot.y)
        seconds = min(max(0.0, seconds), HOLD_LIMIT)
        self._mouse("mousePressed", spot.x, spot.y, "left", 1, 1)
        try:
            self.client.pump(seconds)
        finally:  # Let go even when the wait is cut short: a button left down is a stuck page.
            self._mouse("mouseReleased", spot.x, spot.y, "left", 1, 0)
        self._emit("hold", spot.x, spot.y, spot.width, spot.height, spot.name, f"{seconds:g} s")
        return spot

    def drag(self, source: str, target: str) -> Tuple[Spot, Spot]:
        """Press on one element, carry it along a path, and let go over the other.

        Both are found before anything is pressed; both must be seen at once, or nothing is done.
        """
        start = self.locate(source)
        end = self.locate(target)
        if not self._seen(source) or not self._seen(target):
            raise Blocked(
                "the two must be on the screen at once; make the page shorter or the window taller"
            )
        self._move(start.x, start.y)
        start = self.locate(source)  # Again, after the walk: a menu opened on the way may cover it.
        self._mouse("mousePressed", start.x, start.y, "left", 1, 1)
        try:
            for px, py in path_points(start.x, start.y, end.x, end.y):
                self._mouse("mouseMoved", px, py, buttons=1)
                self.client.pump(MOVE_PAUSE)
            self.x, self.y = end.x, end.y
        finally:  # The button is let go even when the carry fails: nothing is left pressed.
            self._mouse("mouseReleased", self.x, self.y, "left", 1, 0)
        # Where the carry began too, so that the watch view can draw the line from start to end.
        self._emit(
            "drag",
            end.x,
            end.y,
            end.width,
            end.height,
            start.name,
            f"to {end.name}",
            from_x=start.x,
            from_y=start.y,
        )
        return start, end

    def _seen(self, selector: str) -> bool:
        """Whether an element is on the screen now, without scrolling anything."""
        raw = self.client.call(
            "Runtime.evaluate",
            {"expression": f"({VISIBLE})({json.dumps(selector)})", "returnByValue": True},
        )
        data = (raw.get("result") or {}).get("value")
        if not isinstance(data, dict):
            return False
        return (
            0 <= data["top"]
            and data["bottom"] <= data["vh"]
            and 0 <= data["left"]
            and data["right"] <= data["vw"]
        )

    def scroll_to(self, selector: str) -> Spot:
        """Scroll with the wheel the way the element lies, until it is in view; the wheel is at the
        middle of the window."""
        for _ in range(WHEEL_LIMIT):
            raw = self.client.call(
                "Runtime.evaluate",
                {"expression": f"({VISIBLE})({json.dumps(selector)})", "returnByValue": True},
            )
            data = (raw.get("result") or {}).get("value")
            if not isinstance(data, dict):
                break
            down = 0
            if data["top"] < 0:
                down = -WHEEL_STEP
            elif data["bottom"] > data["vh"]:
                down = WHEEL_STEP
            across = 0
            if data["left"] < 0:
                across = -WHEEL_STEP
            elif data["right"] > data["vw"]:
                across = WHEEL_STEP
            if not down and not across:
                break
            self.client.call(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseWheel",
                    "x": data["vw"] / 2,
                    "y": data["vh"] / 2,
                    "deltaX": across,
                    "deltaY": down,
                },
            )
            self.client.pump(0.1)
        spot = self.locate(selector)
        self._emit("scroll", spot.x, spot.y, spot.width, spot.height, spot.name)
        return spot

    def key(self, name: str) -> None:
        """A key, or a shortcut such as "ctrl+k": modifiers first, then the key."""
        parts = [part.strip() for part in name.split("+") if part.strip()]
        if not parts:
            raise Blocked("no key was named")
        modifiers = 0
        for word in parts[:-1]:
            if word.lower() not in MODIFIERS:
                raise Blocked(f"{word} is not a key that can be held")
            modifiers |= MODIFIERS[word.lower()]
        last = parts[-1]
        if last in KEYS:
            key, code, text = KEYS[last]
        elif len(last) == 1 and last.isalnum():
            key, code, text = last.lower(), ord(last.upper()), ""
        else:
            raise Blocked(f"{last} is not a key this hand presses")
        down = {
            "key": key,
            "windowsVirtualKeyCode": code,
            "nativeVirtualKeyCode": code,
            "modifiers": modifiers,
        }
        self.client.call(
            "Input.dispatchKeyEvent",
            {"type": "keyDown", "text": text if not modifiers else "", **down},
        )
        self.client.call("Input.dispatchKeyEvent", {"type": "keyUp", **down})
        self._emit("key", self.x, self.y, 0, 0, "", name)


def press_at(
    client: DevTools,
    x: float,
    y: float,
    sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    name: str = "",
    width: float = 0,
    height: float = 0,
) -> None:
    """A press where a point is, with the path walked there first: for the callers that have a point.

    The press is told to the sink as a click, with the element's name and size, like the hand's own acts.
    """
    hand = Hand(client, sink=sink)
    hand._move(x, y)
    hand._mouse("mousePressed", x, y, "left", 1, 1)
    hand._mouse("mouseReleased", x, y, "left", 1, 0)
    hand._emit("click", x, y, width, height, name)
