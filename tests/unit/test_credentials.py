"""Credential storage and resolution tests."""

import os
import stat
import tempfile
from pathlib import Path

import pytest

from anka.cli.credentials import CredentialManager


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
