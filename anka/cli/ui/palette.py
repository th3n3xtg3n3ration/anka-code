# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's colors, which can change while it runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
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
MASCOTS: Dict[str, str] = {
    "yavru": "a young phoenix",
    "kanat": "a phoenix with raised wings",
    "ruh": "a spirit of embers",
    "none": "no mascot",
}


class Look:
    """The palette and mascot in use. Read it when drawing, do not copy its colors."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.theme, self.mascot = "kor", "yavru"

    def __getattr__(self, name: str) -> str:
        return getattr(PALETTES[self.__dict__["theme"]], name)

    @property
    def palette(self) -> Palette:
        return PALETTES[self.theme]

    def choose(self, name: str) -> None:
        """Switch to a palette or a mascot by its name."""
        if name in PALETTES:
            self.theme = name
        elif name in MASCOTS:
            self.mascot = name
        else:
            raise ValueError(t("Choose one of: {names}", names=", ".join([*PALETTES, *MASCOTS])))

    def load(self) -> None:
        """Restore the saved choice; a damaged file means the defaults."""
        self.reset()
        try:
            saved = json.loads((config_root() / "look.json").read_text(encoding="utf-8"))
            chosen: Tuple[str, str] = (str(saved["theme"]), str(saved["mascot"]))
        except (OSError, ValueError, KeyError, TypeError):
            return
        if chosen[0] in PALETTES and chosen[1] in MASCOTS:
            self.theme, self.mascot = chosen

    def save(self) -> None:
        path = config_root() / "look.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps({"theme": self.theme, "mascot": self.mascot}).encode())


LOOK = Look()
