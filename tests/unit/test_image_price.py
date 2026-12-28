# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/image without a known price: asked once, kept, and shown before each yes."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.cli import image_console
from anka.cli.shell import AnkaInteractiveShell


@pytest.mark.parametrize(
    "said, price",
    [("0.04", 0.04), ("0,04 $", 0.04), ("0.5 dollars", 0.5), ("2", 2.0)],
)
def test_a_typed_price_is_read(said, price):
    assert image_console.parse_price(said) == pytest.approx(price)


@pytest.mark.parametrize("said", ["", "I do not know", "bilmiyorum", "idk", "abc", "-3"])
def test_an_unknown_or_bad_price_is_none(said):
    assert image_console.parse_price(said) is None


def _shell(images, typed):
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.cfg = SimpleNamespace(images=images)
    saved = []

    async def ask_reason(_title):
        return typed

    shell.screen = SimpleNamespace(ask_reason=ask_reason)
    shell._write_personal = lambda key, value: saved.append((key, value))
    return shell, saved


def test_the_price_is_asked_once_and_kept(monkeypatch):
    images = SimpleNamespace(provider="openai", price_usd=0.0, price_asked=False)
    shell, saved = _shell(images, "0.04")
    asyncio.run(shell._ask_picture_price())
    assert saved == [("images.price_usd", 0.04), ("images.price_asked", True)]


def test_i_do_not_know_is_kept_and_not_asked_again():
    images = SimpleNamespace(provider="openai", price_usd=0.0, price_asked=False)
    shell, saved = _shell(images, "I do not know")
    asyncio.run(shell._ask_picture_price())
    assert saved == [("images.price_asked", True)]
    images.price_asked = True
    saved.clear()
    asyncio.run(shell._ask_picture_price())
    assert saved == []


def test_no_question_without_a_provider_or_with_a_known_price():
    for images in (
        SimpleNamespace(provider="", price_usd=0.0, price_asked=False),
        SimpleNamespace(provider="openai", price_usd=0.5, price_asked=False),
    ):
        shell, saved = _shell(images, "0.04")
        asyncio.run(shell._ask_picture_price())
        assert saved == []


def test_the_typed_price_is_written_to_the_settings_file_without_a_question(tmp_path, monkeypatch):
    from anka.cli.config.manager import ConfigManager

    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.config_mgr = ConfigManager(workspace_path=tmp_path)
    shell._reload_settings = lambda key: True
    shell._write_personal("images.price_asked", True)
    path = shell.config_mgr.global_config_path
    assert "price_asked: true" in path.read_text(encoding="utf-8")
