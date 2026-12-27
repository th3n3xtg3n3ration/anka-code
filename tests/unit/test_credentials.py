# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Credential storage and resolution tests."""

import os
import stat
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.cli import credentials
from anka.cli.credentials import CredentialManager, ollama_address


@pytest.fixture
def temp_config_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


def test_credential_manager_file_fallback(temp_config_dir):
    cm = CredentialManager(config_dir=temp_config_dir)

    # Set key for Anthropic
    cm.set_key("anthropic", "sk-ant-test12345")
    key = cm.get_key("anthropic")
    assert key == "sk-ant-test12345"

    # Verify file permissions on POSIX
    if os.name == "posix":
        mode = os.stat(cm.credentials_file).st_mode
        assert not bool(mode & (stat.S_IRWXG | stat.S_IRWXO))


def test_credential_manager_environment_override(temp_config_dir, monkeypatch):
    cm = CredentialManager(config_dir=temp_config_dir)
    cm.set_key("openai", "sk-file-key")

    # Env var should override file storage
    monkeypatch.setenv("OPENAI_API_KEY", "test-env-override-key")
    assert cm.get_key("openai") == "test-env-override-key"


def test_credential_manager_delete_key(temp_config_dir):
    cm = CredentialManager(config_dir=temp_config_dir)
    cm.set_key("deepseek", "sk-deepseek-999")
    assert cm.get_key("deepseek") == "sk-deepseek-999"

    cm.delete_key("deepseek")
    assert cm.get_key("deepseek") is None


def test_list_configured_providers(temp_config_dir):
    cm = CredentialManager(config_dir=temp_config_dir)
    cm.set_key("anthropic", "sk-ant-key")
    cm.set_key("openai", "sk-oai-key")

    configured = cm.list_configured_providers()
    assert "anthropic" in configured
    assert "openai" in configured
    assert "ollama" not in configured


def test_ollama_requires_explicit_configuration(temp_config_dir, monkeypatch):
    cm = CredentialManager(config_dir=temp_config_dir)

    assert cm.load_credentials().ollama_configured is False

    monkeypatch.setenv("OLLAMA_HOST", "http://localhost:11434")
    assert cm.load_credentials().ollama_configured is True
    assert "ollama" in cm.list_configured_providers()


@pytest.mark.parametrize(
    "given, address",
    [
        ("", "http://localhost:11434"),
        ("127.0.0.1:11500", "http://127.0.0.1:11500"),
        ("0.0.0.0", "http://127.0.0.1:11434"),
        (":11500", "http://127.0.0.1:11500"),
        ("[::1]", "http://[::1]:11434"),
        ("my-server", "http://my-server:11434"),
        ("https://ollama.example/", "https://ollama.example"),
    ],
)
def test_the_address_of_ollama_is_read_as_ollama_reads_it(given, address):
    assert ollama_address(given) == address


def test_a_key_store_that_waits_for_an_answer_does_not_hold_the_work(temp_config_dir, monkeypatch):
    """macOS asks in a window whether the program may read a key; at night nobody answers."""
    asked, over = [], threading.Event()

    def waits(_service, name):
        asked.append(name)
        over.wait(20)

    manager = CredentialManager(config_dir=temp_config_dir)
    manager.set_key("groq", "from-the-file")
    monkeypatch.setattr(credentials, "HAS_KEYRING", True)
    monkeypatch.setattr(credentials, "keyring", SimpleNamespace(get_password=waits), raising=False)
    monkeypatch.setattr(credentials, "KEYRING_SECONDS", 0.1)
    monkeypatch.setattr(credentials, "KEYRING_SECONDS_ALONE", 0.1)
    monkeypatch.setattr(credentials, "_keyring_silent", threading.Event())
    try:
        assert manager.get_key("groq") == "from-the-file"
        assert manager.load_credentials().groq_api_key == "from-the-file"
        assert asked == ["groq"]  # One window, not one for each provider.
    finally:
        over.set()


def test_the_key_store_comes_before_the_file(temp_config_dir, monkeypatch):
    manager = CredentialManager(config_dir=temp_config_dir)
    manager.set_key("groq", "from-the-file")
    store = SimpleNamespace(get_password=lambda _service, _name: " from-the-store ")
    monkeypatch.setattr(credentials, "HAS_KEYRING", True)
    monkeypatch.setattr(credentials, "keyring", store, raising=False)
    assert manager.get_key("groq") == "from-the-store"
