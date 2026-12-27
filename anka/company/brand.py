# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A branded build: one signed preset file for name, colours, defaults and rules.

The maker of a build puts ``preset.yaml``, ``preset.yaml.sig`` and ``allowed_signers`` in the
``anka/brand`` folder of the package and signs the file with ``ssh-keygen -Y sign -n anka-brand``.
Nothing in it can loosen anything: its rules only add to the ones of the computer and the company
(see rules.Rules), and its defaults only fill in what the user has not chosen. A preset holds no
key and no address; a preset that does is refused, so no server is reached by it.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from anka.agent.notes import looks_secret
from anka.cli.language import LANGUAGES, t
from anka.cli.ui.palette import APPEARANCES, PALETTES
from anka.company import rules
from anka.company.rules import Layer, Rules, RulesError

BRAND_FOLDER = Path(__file__).resolve().parents[1] / "brand"
PRESET = "preset.yaml"
SIGNATURE = "preset.yaml.sig"
SIGNERS = "allowed_signers"
NAMESPACE = "anka-brand"
MAX_BYTES = 64 * 1024
COLOURS = ("accent", "background", "text", "muted")
DEFAULTS = ("language", "model", "look")
# Commands a build may hide. Nothing that asks, shows or stops a thing is among them.
HIDEABLE = (
    "mascot",
    "theme",
    "colors",
    "copy",
    "sessions",
    "helper",
    "plugins",
    "spec",
    "sync",
    "share",
    "fullscreen",
    "style",
)
LOOKS = (*PALETTES, *APPEARANCES)
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}")
COLOUR = r"#[0-9a-fA-F]{6}"


class Preset(BaseModel):
    """What a build may say. Unknown keys are refused, so no loosening can hide in a typo."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    colours: Dict[str, str] = Field(default_factory=dict)
    defaults: Dict[str, str] = Field(default_factory=dict)
    rules: Rules = Field(default_factory=Rules)
    hide: List[str] = Field(default_factory=list)

    @field_validator("hide")
    @classmethod
    def _hide(cls, value: List[str]) -> List[str]:
        for command in value:
            if command not in HIDEABLE:
                raise ValueError(f"{command} cannot be hidden by a build")
        return value

    @field_validator("name")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if not value.isprintable() or value != value.strip():
            raise ValueError("the name of a build is plain text, without spaces at the ends")
        return value

    @field_validator("colours")
    @classmethod
    def _colours(cls, value: Dict[str, str]) -> Dict[str, str]:
        for key, colour in value.items():
            if key not in COLOURS or not re.fullmatch(COLOUR, colour):
                raise ValueError(f"colour {key!r} is not one of {', '.join(COLOURS)} as #rrggbb")
        return value

    @field_validator("defaults")
    @classmethod
    def _defaults(cls, value: Dict[str, str]) -> Dict[str, str]:
        for key, setting in value.items():
            if key not in DEFAULTS:
                raise ValueError(f"{key} cannot be a default of a build")
            if key == "language" and setting not in LANGUAGES:
                raise ValueError(f"{setting!r} is not a language Anka speaks")
            if key == "look" and setting not in LOOKS:
                raise ValueError(f"{setting!r} is not a colour theme or look of Anka")
            if key == "model" and not MODEL.fullmatch(setting):
                raise ValueError("a model of a build is a plain name, with no address or key")
        return value


@dataclass
class Build:
    name: str
    colours: Dict[str, str] = field(default_factory=dict)
    defaults: Dict[str, str] = field(default_factory=dict)
    rules: Rules = field(default_factory=Rules)
    hide: List[str] = field(default_factory=list)


def _strings(value: object) -> List[str]:
    if isinstance(value, dict):
        return [s for item in value.items() for s in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [s for item in value for s in _strings(item)]
    return [str(value)] if value is not None else []


def load(folder: Optional[Path] = None) -> Optional[Build]:
    """The build's preset, checked, or None when this build has none. Raises RulesError when it is
    there but cannot be used: a broken build stops work, as a broken company file does."""
    folder = folder or BRAND_FOLDER
    path = folder / PRESET
    if not os.path.lexists(path):
        if os.path.lexists(folder / SIGNATURE):
            raise RulesError(t("The build's signature is there without {file}.", file=PRESET))
        return None
    for name in (PRESET, SIGNATURE, SIGNERS):
        if not os.path.lexists(folder / name):
            raise RulesError(t("The build has no {file}, so its preset is not used.", file=name))
        # The build is signed, so its owner does not matter; a link would point somewhere else.
        if os.path.islink(folder / name):
            raise RulesError(t("The build's {file} is a link.", file=name))
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise RulesError(t("{file} is larger than {size} KB.", file=PRESET, size=MAX_BYTES // 1024))
    problem = rules.signature_problem(
        data, folder / SIGNATURE, folder / SIGNERS, namespace=NAMESPACE
    )
    if problem:
        raise RulesError(t("The build's preset cannot be used: {problem}.", problem=problem))
    try:
        raw = yaml.safe_load(data.decode("utf-8")) or {}
        preset = Preset.model_validate(raw)
    except (UnicodeDecodeError, yaml.YAMLError, ValidationError, ValueError) as exc:
        text = " ".join(str(exc).split())[:300]
        raise RulesError(t("The build's preset is not valid: {problem}.", problem=text)) from None
    for text in _strings(raw):
        # A key or an address in a build would reach outside the computer: refused, not used.
        if "://" in text or looks_secret(text):
            raise RulesError(t("The build's preset holds a key or an address, so it is not used."))
    return Build(preset.name, preset.colours, preset.defaults, preset.rules, preset.hide)


def layers() -> Tuple[List[Layer], List[str]]:
    """The build's rules as a layer, and one note; raises RulesError when the preset is broken."""
    build = load()
    if build is None:
        return [], []
    return [Layer("build", build.rules)], [t("Build {name}: its rules are in use", name=build.name)]


def default_setting(key: str) -> str:
    """A default the build sets (model, look); empty when there is none or the build is broken.
    The user's own choice always wins: a caller uses this only when the user has chosen nothing."""
    try:
        build = load()
    except RulesError:
        return ""
    return build.defaults.get(key, "") if build else ""


def hidden_commands() -> List[str]:
    """The commands the build hides; the user's own settings cannot bring them back, a rule cannot either."""
    try:
        build = load()
    except RulesError:
        return []
    return list(build.hide) if build else []


def default_language() -> str:
    """The build's language when the user has not chosen one; empty when there is none."""
    try:
        build = load()
    except RulesError:
        return ""  # Shown by the rules at every door; the language is not the place for it.
    return build.defaults.get("language", "") if build else ""


def lines() -> List[str]:
    """Plain lines for `/build` and `anka company status`: the name, the defaults and the colours."""
    try:
        build = load()
    except RulesError as exc:
        return [str(exc)]
    if build is None:
        return [t("This Anka has no branded build.")]
    out = [t("Build: {name}", name=build.name)]
    out += [
        t("Default {key}: {value}", key=key, value=value) for key, value in build.defaults.items()
    ]
    out += [
        t("Colour {key}: {value}", key=key, value=value) for key, value in build.colours.items()
    ]
    return out


# The page's own background in each look; the accent is painted only where it reads well on it.
LIGHT_BG = "#ffffff"
DARK_BG = "#16120f"
MIN_CONTRAST = 4.5


def _luminance(colour: str) -> float:
    def channel(value: int) -> float:
        part = value / 255
        return part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4

    red, green, blue = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def contrast(first: str, second: str) -> float:
    """The WCAG contrast ratio of two #rrggbb colours, from 1 to 21."""
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def accent_css() -> str:
    """Style for the accent of the build, in the look where it keeps the contrast. Empty when the
    build has no accent or cannot be used: the page then keeps its own colours."""
    try:
        build = load()
    except RulesError:
        return ""  # Refused at every door already; the page does not paint a broken build.
    accent = build.colours.get("accent") if build else None
    if not accent:
        return ""
    rules_css = []
    if contrast(accent, LIGHT_BG) >= MIN_CONTRAST:
        rules_css.append(f":root {{ --link: {accent}; --focus: {accent}; }}")
    if contrast(accent, DARK_BG) >= MIN_CONTRAST:
        rules_css.append(
            "@media (prefers-color-scheme: dark) {"
            f' :root:not([data-appearance="light"]) {{ --link: {accent}; --focus: {accent}; }} }}'
        )
        rules_css.append(
            f':root[data-appearance="dark"] {{ --link: {accent}; --focus: {accent}; }}'
        )
    return "\n".join(rules_css)


def title(default: str) -> str:
    """The window's title: the build's name, or the default when there is no build."""
    try:
        build = load()
    except RulesError:
        return default
    return build.name if build else default
