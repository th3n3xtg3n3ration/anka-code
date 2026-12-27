# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every text colour of the window reads on every background, in light and dark, with each theme.

The test reads the colour rules of app.css, so a change there is checked without a browser.
"""

import re
from pathlib import Path

import pytest

from anka.desktop.page import WINDOW_THEMES

CSS = re.sub(
    r"/\*.*?\*/",
    "",
    (Path(__file__).resolve().parents[2] / "anka" / "desktop" / "page" / "app.css").read_text(
        encoding="utf-8"
    ),
    flags=re.S,
)
TEXT = ("ink", "sub", "muted", "good", "bad", "warn", "link", "focus", "card-ink", "add", "del")
BACKGROUND = (
    "bg",
    "panel",
    "box",
    "side",
    "me",
    "raise",
    "active",
    "card",
    "code",
    "add-bg",
    "del-bg",
)
RULE = re.compile(r"([^{}]+?)\{([^{}]*)\}")
VAR = re.compile(r"--([a-z-]+):\s*([^;]+);")


def rules():
    found = []
    for selector, body in RULE.findall(CSS):
        found.append((" ".join(selector.split()), dict(VAR.findall(body))))
    return found


def colour(value):
    value = value.strip()
    if value.startswith("#"):
        digits = value[1:]
        return tuple(int(digits[i : i + 2], 16) for i in (0, 2, 4))
    raise ValueError(f"not a hex colour: {value}")


def luminance(rgb):
    def channel(value):
        value = value / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(v) for v in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def colours(appearance, theme):
    """The variables that apply for an appearance and a theme, in the order the stylesheet gives them."""
    base = ":root" if appearance == "light" else ':root[data-appearance="dark"]'
    values = {}
    for selector, body in rules():
        if selector == base:
            values.update(body)
    for selector, body in rules():
        if appearance == "light" and selector == f':root[data-theme="{theme}"]':
            values.update(body)
        if appearance == "dark" and selector in (
            f':root:not([data-appearance="light"])[data-theme="{theme}"]',
            f':root[data-appearance="dark"][data-theme="{theme}"]',
        ):
            values.update(body)
    return {name: colour(value) for name, value in values.items() if value.startswith("#")}


@pytest.mark.parametrize("appearance", ["light", "dark"])
@pytest.mark.parametrize("theme", WINDOW_THEMES)
def test_every_text_reads_on_every_background(appearance, theme):
    values = colours(appearance, theme)
    assert len(values) > 20, "the palette was not read from app.css"
    weak = []
    for text in TEXT:
        for background in BACKGROUND:
            if text in values and background in values:
                ratio = contrast(values[text], values[background])
                if ratio < 4.5:
                    weak.append(f"{text} on {background}: {ratio:.2f}")
    assert not weak, f"{appearance} {theme}: " + "; ".join(weak)


def test_the_standard_theme_adds_no_accent_rule():
    accents = [
        selector
        for selector, body in rules()
        if "--link" in body and 'data-theme="kor"' in selector
    ]
    assert not accents


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    return folder


@pytest.fixture
def api(config_dir, monkeypatch):
    from anka.cli import update
    from anka.desktop import api as api_module

    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    return api_module.Api(folder=None)


def test_a_chosen_theme_is_the_console_palette_and_comes_back_on_the_next_start(api, config_dir):
    import json

    from anka.desktop.api import personal_theme

    assert personal_theme() == "kor"  # Nothing saved yet: the standard look.
    (config_dir / "look.json").write_text(
        json.dumps({"theme": "kor", "mascot": "yavru", "moods": True})
    )
    assert api.call("set_theme", {"theme": "gece"})["theme"] == "gece"
    saved = json.loads((config_dir / "look.json").read_text(encoding="utf-8"))
    assert saved == {"theme": "gece", "mascot": "yavru", "moods": True}  # The other choices stay.
    assert personal_theme() == "gece"


def test_an_unknown_theme_is_refused_and_nothing_is_written(api, config_dir):
    answer = api.call("set_theme", {"theme": "mavi"})
    assert answer["ok"] is False
    assert not (config_dir / "look.json").exists()


def test_the_page_starts_with_the_saved_theme_and_only_known_themes_are_put_in():
    from anka.desktop.page import desktop_page

    html = desktop_page("n", "system", "orman")
    assert 'data-theme="orman"' in html
    assert 'data-theme="kor"' in desktop_page(
        "n", "system", "mavi"
    )  # Not a window theme: the standard look.
