# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A branded build's model, look and hidden commands really take effect; the user's choice wins."""

from types import SimpleNamespace

import pytest

from anka.cli import commands
from anka.cli.ui.palette import LOOK
from anka.gateway import router
from tests.unit.test_company_brand import PRESET_OK, _resign, build, keys  # noqa: F401
from tests.unit.test_console import console_shell  # noqa: F401

BUILT = PRESET_OK.replace(
    "defaults:\n  language: tr\n",
    "defaults:\n  language: tr\n  model: acme-small-1\n  look: gece\n",
).replace("rules:\n", "hide: [mascot, copy]\nrules:\n")

NO_KEYS = SimpleNamespace(
    openrouter_api_key="",
    anthropic_api_key="",
    openai_api_key="",
    deepseek_api_key="",
    gemini_api_key="",
    ollama_host="",
)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("ANKA_MODEL", raising=False)
    yield
    commands.hide([])
    LOOK.reset()


def test_the_build_model_is_the_default_when_the_user_chose_none(build, keys, monkeypatch):
    _resign(keys, build, BUILT)
    monkeypatch.setattr(router, "saved_model", lambda: "")
    assert router.resolve_default_model(NO_KEYS) == "acme-small-1"


def test_the_users_own_model_wins_over_the_build(build, keys, monkeypatch):
    _resign(keys, build, BUILT)
    monkeypatch.setattr(router, "saved_model", lambda: "user-chosen-model")
    assert router.resolve_default_model(NO_KEYS) == "user-chosen-model"


def test_the_users_environment_model_wins_over_the_build(build, keys, monkeypatch):
    _resign(keys, build, BUILT)
    monkeypatch.setenv("ANKA_MODEL", "env-model")
    assert router.resolve_default_model(NO_KEYS) == "env-model"


def test_the_build_look_applies_only_when_the_user_saved_none(build, keys):
    _resign(keys, build, BUILT)
    LOOK.load()
    assert LOOK.theme == "gece"
    LOOK.theme = "kor"
    LOOK.save()
    LOOK.load()
    assert LOOK.theme == "kor"  # The saved choice of the user wins.


def test_a_hidden_command_is_not_found_nor_listed(build, keys):
    _resign(keys, build, BUILT)
    from anka.company import brand

    commands.hide(brand.hidden_commands())
    assert (
        commands.resolve_command("/mascot") is None
    )  # The alias of a hidden command is hidden too.
    assert commands.resolve_command("/copy") is None
    assert commands.resolve_command("/help") is not None
    assert all(c.name != "/copy" for c in commands.find_commands("c"))
    # Typing a hidden name suggests nothing: a visible command with a similar meaning is not put in its place.
    assert commands.find_commands("copy") == []


async def test_typing_a_hidden_command_says_it_is_not_part_of_this_build(
    build, keys, console_shell
):
    _resign(keys, build, BUILT)
    commands.hide(["mascot"])
    with pytest.raises(RuntimeError, match="/mascot (is not part of this build|bu sürümde yok)"):
        await console_shell.handle("/mascot")


async def test_a_plain_sentence_cannot_reach_a_hidden_command(build, keys, console_shell):
    _resign(keys, build, BUILT)
    commands.hide(["theme"])
    await console_shell._console_action("theme", "", True)
    said = console_shell.console.file.getvalue()  # In the language the build chose.
    assert "/theme is not part of this build" in said or "/theme bu sürümde yok" in said
