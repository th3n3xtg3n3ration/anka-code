# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The look of Anka Desktop: light, dark or the computer's own; kept in the user's settings."""

from __future__ import annotations

import os
import re

import pytest

from anka.cli import update
from anka.cli.config.manager import PERSONAL_SETTINGS, AnkaCLIConfig
from anka.desktop import api as api_module
from anka.desktop.api import Api, personal_appearance
from anka.desktop.page import PAGE_DIR, desktop_page


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    return folder


@pytest.fixture
def api(config_dir, monkeypatch):
    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    return Api(folder=None)


def test_the_setting_is_the_users_own_and_defaults_to_the_computers_look():
    assert AnkaCLIConfig().appearance == "system"
    assert "appearance" in PERSONAL_SETTINGS  # A project's own files can never set it.


def test_the_users_setting_is_read_and_a_wrong_one_gives_the_computers_look(config_dir):
    assert personal_appearance() == "system"  # No file yet.
    (config_dir / "anka.yaml").write_text("appearance: dark\n", encoding="utf-8")
    assert personal_appearance() == "dark"
    (config_dir / "anka.yaml").write_text("appearance: blue\n", encoding="utf-8")
    assert personal_appearance() == "system"


def test_choosing_a_look_writes_the_users_file_and_keeps_the_other_settings(api, config_dir):
    (config_dir / "anka.yaml").write_text("desktop_close: keep\n", encoding="utf-8")
    answer = api.call("set_appearance", {"appearance": "light"})
    assert answer == {"ok": True, "appearance": "light"}
    text = (config_dir / "anka.yaml").read_text(encoding="utf-8")
    assert "appearance: light" in text and "desktop_close: keep" in text
    assert personal_appearance() == "light"
    assert api.call("set_appearance", {"appearance": "blue"})["ok"] is False
    assert api.call("start", {})["appearance"] == "light"


def test_the_look_is_in_the_first_markup_before_the_style(config_dir):
    html = desktop_page("nonce", "dark")
    assert '<html lang="en" data-appearance="dark" data-theme="kor">' in html
    assert html.index("data-appearance") < html.index("<style")
    assert 'data-appearance="system"' in desktop_page("nonce", "blue")


def _colours(block: str) -> dict:
    return {name: value for name, value in re.findall(r"--(\w[\w-]*):\s*(#[0-9a-fA-F]{6})", block)}


def _block(css: str, selector: str) -> str:
    start = css.index(selector)
    return css[css.index("{", start) + 1 : css.index("}", start)]


def _luminance(colour: str) -> float:
    channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _ratio(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_text_reaches_four_and_a_half_to_one_in_both_looks():
    css = (PAGE_DIR / "app.css").read_text(encoding="utf-8")
    light = _colours(_block(css, ":root {"))
    dark = {**light, **_colours(_block(css, ':root[data-appearance="dark"]'))}
    texts = ["ink", "sub", "muted", "warn", "good", "bad", "link", "add", "del"]
    backgrounds = ["bg", "panel", "raise"]
    for name, look in (("light", light), ("dark", dark)):
        for text in texts:
            for back in backgrounds:
                ratio = _ratio(look[text], look[back])
                assert ratio >= 4.5, (name, text, back, round(ratio, 2))
        assert _ratio(look["yellow-ink"], look["yellow"]) >= 4.5, name
    # Yellow is a surface, never a text: on white nobody can read it.
    assert not re.search(r"(?<![-\w])color: var\(--yellow\)", css)


def test_settings_open_in_the_editor_and_the_page_gives_no_path(api, config_dir, monkeypatch):
    opened = []
    monkeypatch.setattr(
        api_module.subprocess, "Popen", lambda command, **kwargs: opened.append(command)
    )
    monkeypatch.setattr(api_module.sys, "platform", "linux")
    assert api.call("open_settings", {"path": "/etc/passwd"}) == {"ok": True}
    editor = "notepad" if os.name == "nt" else "xdg-open"
    assert opened == [[editor, str(config_dir / "anka.yaml")]]
    assert (
        config_dir / "anka.yaml"
    ).exists()  # Made empty when there was none, so the editor has a file.
