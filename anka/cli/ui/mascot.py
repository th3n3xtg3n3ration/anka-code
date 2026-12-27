# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka's mascot: a small animated picture of what Anka is doing.

Pictures are grids of letters, one per pixel. A terminal cell shows two pixels,
one above the other, so six rows of pixels take three lines.
"""

from __future__ import annotations

from typing import Dict, List, NamedTuple, Sequence, Tuple

from prompt_toolkit.formatted_text import StyleAndTextTuples

from anka.cli.ui.palette import LOOK

BODY_WIDTH, PROP_WIDTH, HEIGHT = 8, 5, 6
WIDTH = BODY_WIDTH + 1 + PROP_WIDTH

# "L" and "R" mark the eyes, two pixels each.
BODIES: Dict[str, Tuple[str, ...]] = {
    "yavru": (
        "...rr...",
        ".oooooo.",
        ".LLooRR.",
        "roobboor",
        ".occcco.",
        "..b..b..",
    ),
    "kanat": (
        "r..rr..r",
        "ro.oo.or",
        ".LLooRR.",
        "roobboor",
        "..oyyo..",
        "..b..b..",
    ),
    "ruh": (
        "..r..r..",
        ".rrorrr.",
        "rLLooRRr",
        "rooyyoor",
        ".ryyyyr.",
        "..rrrr..",
    ),
}
# Left and right eye.
EYES = {
    "open": ("wk", "kw"),
    "left": ("kw", "kw"),
    "right": ("wk", "wk"),
    "shut": ("ok", "ko"),
}
EMPTY = "." * PROP_WIDTH


def _dots(lit: int) -> List[str]:
    row = ".".join("y" if index == lit else "f" for index in range(3))
    return [EMPTY, EMPTY, EMPTY, row]


def _book(turning: bool) -> List[str]:
    return [EMPTY, "w...w" if turning else "ww.ww", "wmwmw", "wmbmw", "wwbww"]


def _lens(offset: int) -> List[str]:
    rows = [".yy", "y..y", "y..y", ".yy", "....y"[offset:]]
    return [EMPTY] * offset + ["." * offset + row for row in rows]


def _pencil(offset: int) -> List[str]:
    rows = ["...r", "..y", ".y", "b"]
    return [*("." * offset + row for row in rows), EMPTY, "m" * (offset * 2 + 1)]


def _bolt(color: str) -> List[str]:
    return [row.replace("y", color) for row in ["..yy", ".yy", "yyyy", "..y", ".y"]]


def _checklist(done: int) -> List[str]:
    rows: List[str] = []
    for index in range(3):
        rows += [("g" if index < done else "f") + ".mmm", EMPTY]
    return rows


class Mood(NamedTuple):
    eyes: Sequence[str]
    props: Sequence[Sequence[str]]
    seconds: float
    # Pixels the feet move sideways in every other frame.
    step: int = 0


MOODS: Dict[str, Mood] = {
    "idle": Mood(["open"], [[]], 1.0),
    "thinking": Mood(["open", "open", "left"], [_dots(0), _dots(1), _dots(2)], 0.35),
    "reading": Mood(["right"], [_book(False)] * 3 + [_book(True)], 0.4),
    "searching": Mood(["left", "right"], [_lens(0), _lens(1)], 0.4),
    "writing": Mood(["right"], [_pencil(0), _pencil(1)], 0.25),
    "running": Mood(["open"], [_bolt(color) for color in "yoyr"], 0.2, step=-1),
    "planning": Mood(["right"], [_checklist(n) for n in range(4)], 0.6),
    "happy": Mood(["shut"], [["....g", "...g", "g.g", ".g"]], 0.35, step=1),
    "sad": Mood(["shut"], [["x..x", ".xx", ".xx", "x..x"]], 0.5),
    "waiting": Mood(
        ["shut"], [["..mmm", "...m", "..mmm"], ["", "..fff", "...f", "..fff"]], 0.8
    ),  # Quiet moods, shown only when the user turns them on: night, a long job done, a failure mended.
    "night": Mood(["shut"], [["..fff", "...f", "..mmm", ""], ["", "..fff", "...f", "..mmm"]], 1.2),
    "done": Mood(["open"], [["....g", "...g", "g.g", ".g"]], 0.8),
    "mended": Mood(["open", "shut"], [["g...g", ".g.g", "..g.."], ["g...g", ".g.g", "..g.."]], 0.5),
}
QUIET = ("night", "done", "mended")


def idle_mood(hour: int) -> str:
    """The idle picture: asleep from ten at night to six in the morning, when moods are on."""
    return "night" if LOOK.moods and (hour >= 22 or hour < 6) else "idle"


def mood_for(name: str) -> str:
    """The mood to draw: a quiet one only while the user has them on; otherwise the idle picture."""
    if name in QUIET and LOOK.moods:
        return name
    return name if name not in QUIET else "idle"


COLORS = {
    "r": "dark",
    "o": "accent",
    "y": "light",
    "c": "belly",
    "b": "beak",
    "k": "pupil",
    "w": "white",
    "g": "good",
    "x": "bad",
    "m": "muted",
    "f": "faint",
}


def pixels(mascot: str, mood: str, now: float) -> List[str]:
    """Return one frame as rows of color letters."""
    look = MOODS[mood]
    frame = int(now / look.seconds)
    left, right = EYES[look.eyes[frame % len(look.eyes)]]
    body = [row.replace("LL", left).replace("RR", right) for row in BODIES[mascot]]
    if look.step and frame % 2:
        feet = body[-1]
        body[-1] = feet[-look.step :] + feet[: -look.step]
    prop = list(look.props[frame % len(look.props)])
    prop += [EMPTY] * (HEIGHT - len(prop))
    return [f"{row}.{extra:.<{PROP_WIDTH}}" for row, extra in zip(body, prop)]


def picture(mood: str, now: float) -> StyleAndTextTuples:
    """Draw one frame in the current colors."""
    rows = pixels(LOOK.mascot, mood, now)
    parts: StyleAndTextTuples = []
    for upper, lower in zip(rows[::2], rows[1::2]):
        for top, bottom in zip(upper, lower):
            if top == bottom == ".":
                parts.append(("", " "))
            elif bottom == ".":
                parts.append((f"fg:{getattr(LOOK, COLORS[top])}", "▀"))
            elif top == ".":
                parts.append((f"fg:{getattr(LOOK, COLORS[bottom])}", "▄"))
            else:
                colors = f"fg:{getattr(LOOK, COLORS[top])} bg:{getattr(LOOK, COLORS[bottom])}"
                parts.append((colors, "▀"))
        parts.append(("", "\n"))
    return parts[:-1]
