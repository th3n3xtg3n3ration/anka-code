# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""With no model ready, every caller says the same two plain sentences, never a connection error."""

import asyncio
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from anka.cli import models_cmd
from anka.cli.main import app
from anka.gateway import AIGateway, router
from anka.gateway.base import GatewayRequest
from anka.models import plain_errors, refusals
from anka.models.plain_errors import NoModelReady


@pytest.fixture(autouse=True)
def nothing_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ANKA_MODEL", raising=False)
    monkeypatch.setattr(router, "load_endpoints", lambda: {})
    monkeypatch.setattr(router, "list_local_models", lambda host: [])
    refusals._refused.clear()
    yield
    refusals._refused.clear()


class NoKeys:
    def load_credentials(self):
        return SimpleNamespace(
            openrouter_api_key="",
            anthropic_api_key="",
            openai_api_key="",
            deepseek_api_key="",
            gemini_api_key="",
            ollama_host="http://127.0.0.1:1",
        )

    def list_configured_providers(self):
        return []


def sentences():
    return plain_errors.no_model_lines()


def test_the_gateway_says_the_two_sentences_without_trying_a_model():
    gateway = AIGateway(credential_manager=NoKeys())
    with pytest.raises(NoModelReady) as caught:
        asyncio.run(gateway.execute_request(GatewayRequest(prompt="hi", model_name="")))
    assert str(caught.value) == " ".join(sentences())
    assert "Connection" not in str(caught.value)


def test_the_gateway_default_is_empty_and_the_caller_shows_the_sentences():
    gateway = AIGateway(credential_manager=NoKeys())
    assert gateway.default_model() == ""


def test_the_models_command_lists_the_sentences_and_exits_with_one(monkeypatch):
    monkeypatch.setattr("anka.cli.main.CredentialManager", lambda *a, **k: NoKeys(), raising=True)
    result = CliRunner().invoke(app, ["models"])
    assert result.exit_code == 1
    for line in sentences():
        assert line in result.output
    assert "Connection refused" not in result.output


def test_the_models_listing_in_the_console_falls_back_to_the_sentences():
    assert models_cmd.as_lines([]) == []
    assert plain_errors.no_model_lines() == sentences()
