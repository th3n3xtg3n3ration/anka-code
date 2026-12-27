# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reply styles: built-in and the user's own; they change the wording only."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.agent import styles
from anka.cli import style_console
from anka.cli.config.manager import ConfigManager


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


def test_built_in_styles_are_short_and_say_they_change_wording_only():
    for name in styles.BUILT_IN:
        text = styles.block(name)
        assert text.startswith(styles.FRAME)
        assert "wording" in text
        assert len(text) / 4 < 60  # About sixty tokens at most, as the rule says.


def test_off_and_no_style_add_nothing():
    assert styles.block("off") == ""
    assert styles.block("") == ""
    assert styles.block("nonesuch") == ""


def test_a_style_of_the_user_is_read_from_the_anka_folder(tmp_path):
    folder = styles.folder()
    folder.mkdir(parents=True)
    (folder / "pirate.md").write_text("Talk like a sailor in one line.\n", encoding="utf-8")
    assert styles.text_of("pirate") == ("Talk like a sailor in one line.", None)
    assert "sailor" in styles.block("pirate")
    assert "pirate" in styles.available()


def test_long_empty_missing_and_bad_names_are_refused():
    folder = styles.folder()
    folder.mkdir(parents=True)
    (folder / "long.md").write_text("x" * 2001, encoding="utf-8")
    (folder / "empty.md").write_text("  \n", encoding="utf-8")
    assert styles.text_of("long") == (None, "long")
    assert styles.text_of("empty") == (None, "empty")
    assert styles.text_of("gone") == (None, "missing")
    assert styles.text_of("../secret") == (None, "name")


def test_style_command_sets_the_user_setting_and_refreshes_the_prompt(tmp_path):
    calls = []
    agent = SimpleNamespace(style="")
    lines = []
    shell = SimpleNamespace(
        cfg=SimpleNamespace(style="off"),
        config_mgr=ConfigManager(workspace_path=tmp_path),
        agent=agent,
        console=SimpleNamespace(print=lambda *parts, **_kw: lines.append(str(parts[0]))),
        _reload_settings=lambda key: calls.append(key),
    )
    asyncio.run(style_console.command(shell, "teach"))
    assert agent.style == "teach"
    assert calls == ["style"]
    assert "style: teach" in shell.config_mgr.global_config_path.read_text()


def test_style_command_refuses_a_missing_file(tmp_path):
    shell = SimpleNamespace(cfg=SimpleNamespace(style="off"), config_mgr=ConfigManager(tmp_path))
    with pytest.raises(RuntimeError):
        asyncio.run(style_console.command(shell, "gone"))
