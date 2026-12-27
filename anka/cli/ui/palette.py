# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's colors, which can change while it runs."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from typing import Dict, Tuple

from anka.cli.language import t
from anka.workspace import atomic_write, config_root


@dataclass(frozen=True)
class Palette:
    """Text colors, and the colors the mascot is painted with."""

    description: str
    accent: str
    dark: str
    light: str
    belly: str
    beak: str
    good: str
    bad: str
    warn: str
    code: str
    muted: str = "#8a8f98"
    faint: str = "#5c6068"
    pupil: str = "#1b1518"
    white: str = "#ffffff"
    # A request in the scrollback, and the highlighted answer to a question.
    band: str = "#efe7dd on #2a2521"


PALETTES: Dict[str, Palette] = {
    "kor": Palette(
        "embers: orange, red, gold",
        accent="#ff8c42",
        dark="#d9432f",
        light="#ffc857",
        belly="#ffe8c7",
        beak="#ffc857",
        good="#7fd88f",
        bad="#ff6b6b",
        warn="#f2c14e",
        code="#f2b38a",
    ),
    "safak": Palette(
        "dawn: pink, violet, gold",
        accent="#ff6f91",
        dark="#b14aed",
        light="#ffc75f",
        belly="#ffe3ec",
        beak="#ffc75f",
        good="#7fe0b0",
        bad="#ff5c5c",
        warn="#ffc75f",
        code="#d9a6f5",
    ),
    "cini": Palette(
        "Iznik tiles: turquoise, cream, coral",
        accent="#2ec4b6",
        dark="#0f7c8c",
        light="#9bf0e1",
        belly="#f4f1de",
        beak="#ff9f5a",
        good="#9be564",
        bad="#ff6f61",
        warn="#ff9f5a",
        code="#9bf0e1",
    ),
    "mavi": Palette(
        "blue flame: blue, ice, gold",
        accent="#5aa9ff",
        dark="#3a5bd9",
        light="#b8e1ff",
        belly="#eef6ff",
        beak="#ffc857",
        good="#7fe0b0",
        bad="#ff7a7a",
        warn="#ffc857",
        code="#b8e1ff",
    ),
}
PALETTES["gece"] = Palette(
    "night: blue and silver",
    accent="#8ab4f8",
    dark="#2d4a8a",
    light="#c9d6f0",
    belly="#eef2fb",
    beak="#f2c879",
    good="#86d6a6",
    bad="#ff8a80",
    warn="#f2c879",
    code="#b7c9ef",
)
PALETTES["orman"] = Palette(
    "forest: green and gold",
    accent="#7bd389",
    dark="#2f6b3a",
    light="#c5e8a0",
    belly="#f1f7e8",
    beak="#e0b35a",
    good="#9be08f",
    bad="#ff8d7a",
    warn="#e8c15c",
    code="#b6e0a8",
)
PALETTES["kum"] = Palette(
    "sand: amber and clay",
    accent="#e0a458",
    dark="#9c5b2e",
    light="#f2d49b",
    belly="#fbf1dc",
    beak="#d9822b",
    good="#9cc97a",
    bad="#ef7266",
    warn="#e8b04a",
    code="#e8c89a",
)
MASCOTS: Dict[str, str] = {
    "yavru": "a young phoenix",
    "kanat": "a phoenix with raised wings",
    "ruh": "a spirit of embers",
    "none": "no mascot",
}


# The look: "system" follows the terminal's background, else uses colors that read on both.
APPEARANCES = ("system", "dark", "light")
# The colors of text and of the bands behind it; the mascot's own colors stay as they are.
TEXT_FIELDS = ("accent", "good", "bad", "warn", "code", "muted", "faint", "white", "band")
FLAT_TEXT = {
    "light": {
        "muted": "#5b6068",
        "faint": "#8a8f97",
        "white": "#1d1b19",
        "band": "#1d1b19 on #ebe4da",
    },
    "neutral": {
        "muted": "#8a8f98",
        "faint": "#7a7f88",
        "white": "#5f5f5f",
        "band": "#1a1a1a on #b8b8b8",
    },
}


# What the terminal said when the console asked it once at the start; "" when it did not.
_ASKED: Dict[str, str] = {"background": ""}


def remember_background(value: str) -> None:
    _ASKED["background"] = value if value in ("dark", "light") else ""


def background() -> str:
    """ "dark" or "light" when the terminal says so; else "". COLORFGBG is read before any question."""
    last = os.environ.get("COLORFGBG", "").rsplit(";", 1)[-1].strip()
    if last.isdigit():
        return "light" if int(last) in (7, 15) else "dark"
    return _ASKED["background"]


def variant_of(appearance: str) -> str:
    """The look in force: "dark", "light", or "neutral" when system cannot tell the background."""
    if appearance == "system":
        return background() or "neutral"
    return appearance if appearance in APPEARANCES else "dark"


def _mixed(color: str, other: str, share: float) -> str:
    """A color part way to another, both as #rrggbb."""
    first = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    second = [int(other[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in zip(first, second))


def luminance(color: str) -> float:
    """Relative brightness of a #rrggbb color, from 0 (black) to 1 (white)."""

    def channel(index: int) -> float:
        value = int(color[index : index + 2], 16) / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)


def _at_luminance(color: str, target: float) -> str:
    """The same hue, darker or lighter, until its brightness is the target."""
    low, high = 0.0, 1.0
    for _ in range(30):
        middle = (low + high) / 2
        if luminance(_mixed(color, "#000000", 1 - middle)) > target:
            high = middle
        else:
            low = middle
    return _mixed(color, "#000000", 1 - low)


def _overrides(palette: Palette, variant: str) -> Dict[str, str]:
    if variant == "dark":
        return {}
    names = ("accent", "good", "bad", "warn", "code")
    if variant == "light":  # Half as bright: over 5:1 on white, same hue.
        values = {name: _mixed(getattr(palette, name), "#000000", 0.5) for name in names}
    else:  # Mid-dark: about 4:1 on white and 5:1 on black, so it reads on both.
        values = {name: _at_luminance(getattr(palette, name), 0.2) for name in names}
    return {**values, **FLAT_TEXT[variant]}


_ADAPTED: Dict[Tuple[str, str], Palette] = {}


def saved_theme() -> str:
    """The palette the user saved; "kor" when there is none or the file cannot be read."""
    try:
        saved = json.loads((config_root() / "look.json").read_text(encoding="utf-8"))
        name = str(saved.get("theme", "kor"))
    except (OSError, ValueError, AttributeError):
        return "kor"
    return name if name in PALETTES else "kor"


def save_theme(name: str) -> None:
    """Keep the palette in the user's look file; the mascot and the moods already there stay."""
    path = config_root() / "look.json"
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    body.setdefault("mascot", "yavru")
    body.setdefault("moods", False)
    body["theme"] = name
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(body).encode())


class Look:
    """The palette, mascot and look in use. Read it when drawing, do not copy its colors."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.theme, self.mascot, self.appearance = "kor", "yavru", "system"
        self.moods = False  # The quiet moods of the mascot are off until the user turns them on.

    @property
    def look_variant(self) -> str:
        return variant_of(self.appearance)

    def __getattr__(self, name: str) -> str:
        theme, variant = self.__dict__["theme"], variant_of(self.__dict__["appearance"])
        key = (theme, variant)
        if key not in _ADAPTED:
            palette = PALETTES[theme]
            _ADAPTED[key] = replace(palette, **_overrides(palette, variant))
        return getattr(_ADAPTED[key], name)

    @property
    def palette(self) -> Palette:
        return PALETTES[self.theme]

    def choose(self, name: str) -> None:
        """Switch to a palette, a mascot or a look by its name."""
        if name in PALETTES:
            self.theme = name
        elif name in MASCOTS:
            self.mascot = name
        elif name in APPEARANCES:
            self.appearance = name
        else:
            names = [*PALETTES, *MASCOTS, *APPEARANCES]
            raise ValueError(t("Choose one of: {names}", names=", ".join(names)))

    def load(self) -> None:
        """Restore the saved choice; a damaged file means the defaults, or a branded build's look."""
        self.reset()
        try:
            saved = json.loads((config_root() / "look.json").read_text(encoding="utf-8"))
            chosen: Tuple[str, str] = (str(saved["theme"]), str(saved["mascot"]))
        except (OSError, ValueError, KeyError, TypeError):
            self._built_look()
            return
        if chosen[0] in PALETTES and chosen[1] in MASCOTS:
            self.theme, self.mascot = chosen
            self.moods = saved.get("moods") is True

    def _built_look(self) -> None:
        """The look of a branded build when the user has saved none; the user's own choice wins."""
        from anka.company import brand  # Imported here: the palette is read at every start.

        built = brand.default_setting("look")
        if built in PALETTES:
            self.theme = built
        elif built in APPEARANCES:
            self.appearance = built

    def save(self) -> None:
        path = config_root() / "look.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {"theme": self.theme, "mascot": self.mascot, "moods": self.moods}
        atomic_write(path, json.dumps(body).encode())


LOOK = Look()
