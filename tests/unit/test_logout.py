# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/logout PROVIDER and `anka auth remove`: a saved key goes after a yes; variables are only named."""

import asyncio

from typer.testing import CliRunner

from anka.cli.credentials import CredentialManager
from anka.cli.main import app
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811

SECRET = "sk-" + "test0123456789abcdef"


def saved(tmp_path, provider="openai"):
    manager = CredentialManager(config_dir=tmp_path)
    manager.delete_key(provider)
    manager.set_key(provider, SECRET)
    return manager


def test_removing_a_saved_key_leaves_none_behind(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    manager = saved(tmp_path)
    assert manager.is_saved("openai")
    assert manager.remove_saved("openai") == []
    assert not manager.is_saved("openai")


def test_an_environment_variable_is_named_and_never_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    manager = saved(tmp_path)
    still = manager.remove_saved("openai")
    assert still == ["OPENAI_API_KEY"]
    assert SECRET not in " ".join(still)


def test_logout_asks_first_and_removes_on_yes(shell, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    shell.cred_mgr = CredentialManager(config_dir=tmp_path)
    saved(tmp_path)
    shell.answer = ""
    asyncio.run(shell._command_logout("openai"))
    assert shell.cred_mgr.is_saved("openai")  # No is the default.
    shell.answer = "yes"
    asyncio.run(shell._command_logout("openai"))
    assert not shell.cred_mgr.is_saved("openai")


def test_logout_says_when_nothing_is_saved_or_the_name_is_unknown(shell, tmp_path):
    shell.cred_mgr = CredentialManager(config_dir=tmp_path)
    try:
        asyncio.run(shell._command_logout("openai"))
    except RuntimeError as exc:
        assert "No key of openai is saved" in str(exc)
    else:
        raise AssertionError("nothing is saved, so nothing is removed")
    try:
        asyncio.run(shell._command_logout("nosuch"))
    except RuntimeError as exc:
        assert "Choose one of" in str(exc)
    else:
        raise AssertionError("an unknown provider is refused")


def test_the_terminal_removes_after_a_yes(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    saved(tmp_path)
    result = CliRunner().invoke(app, ["auth", "remove", "openai"], input="y\n")
    assert result.exit_code == 0, result.output
    assert not CredentialManager(config_dir=tmp_path).is_saved("openai")
