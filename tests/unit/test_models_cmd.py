# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka models: the same models as /model, as lines or as one JSON object for scripts."""

import json

import pytest
from typer.testing import CliRunner

from anka.cli import models_cmd
from anka.cli.credentials import Credentials
from anka.cli.main import app
from anka.gateway import router
from anka.gateway.router import AIGateway


class FakeCredentials:
    """Stands in for the key store; the real one is used by test_real_credentials_class."""

    def __init__(self, providers, host="http://127.0.0.1:1"):
        self.providers = providers
        self.host = host

    def list_configured_providers(self):
        return list(self.providers)

    def load_credentials(self):
        # The real dataclass, with a fake key for each provider named.
        keys = {f"{name}_api_key": "test-key" for name in self.providers if name != "ollama"}
        return Credentials(ollama_host=self.host, **keys)


@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    monkeypatch.setattr(models_cmd, "list_local_models", lambda host: ["llama-local"])
    monkeypatch.setattr(models_cmd, "endpoint_models", lambda endpoints: ["lab/fast"])
    monkeypatch.setattr(models_cmd, "load_endpoints", lambda: {"lab": object()})


def test_a_provider_with_a_key_lists_its_models_and_the_others_do_not():
    found = models_cmd.entries(FakeCredentials(["anthropic"]))
    ids = [item["id"] for item in found]
    anthropic = [m for m, p in AIGateway.SUPPORTED_MODELS.items() if p == "anthropic"]
    assert anthropic and set(anthropic) <= set(ids)
    assert all(item["provider"] != "openrouter" for item in found if item["source"] == "provider")
    assert picked(found, "lab/fast")["source"] == "server"
    assert picked(found, "llama-local")["provider"] == "ollama"


def test_ollama_is_not_a_provider_with_a_key():
    found = models_cmd.entries(FakeCredentials(["ollama"]))
    assert not [item for item in found if item["source"] == "provider"]


def picked(found, model):
    return next(item for item in found if item["id"] == model)


def test_the_default_is_marked_once_and_the_free_ones_are_marked_free():
    found = models_cmd.entries(FakeCredentials(["anthropic"]))
    assert [item["id"] for item in found if item["default"]] == ["claude-sonnet-5-6"]
    assert picked(found, "claude-sonnet-5-6")["free"] is False
    # With an OpenRouter key, the free router is the default, as a request uses it.
    free_found = models_cmd.entries(FakeCredentials(["anthropic", "openrouter"]))
    assert [item["id"] for item in free_found if item["default"]] == [router.FREE_MODEL]
    assert picked(free_found, router.FREE_MODEL)["free"] is True


def test_the_lines_put_a_star_before_the_default_and_say_free():
    lines = models_cmd.as_lines(models_cmd.entries(FakeCredentials(["anthropic"])))
    assert [line for line in lines if line.startswith("*")] == [
        "* claude-sonnet-5-6  anthropic, provider"
    ]
    free_lines = models_cmd.as_lines(models_cmd.entries(FakeCredentials(["openrouter"])))
    assert f"* {router.FREE_MODEL}  openrouter, provider, free" in free_lines


def test_the_json_is_one_object_with_every_field(monkeypatch):
    result = CliRunner().invoke(app, ["models", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert set(data) == {"models"}
    assert all(
        {"id", "provider", "source", "default", "free"} <= set(item) for item in data["models"]
    )


def test_hostile_names_stay_inside_the_json(monkeypatch):
    monkeypatch.setattr(models_cmd, "endpoint_models", lambda endpoints: ['x"\n}, {"id": "evil'])
    found = models_cmd.entries(FakeCredentials([]))
    data = json.loads(models_cmd.as_json(found))
    assert [item["id"] for item in data["models"]] == ['x"\n}, {"id": "evil', "llama-local"]


def test_no_model_is_a_failure_for_scripts(monkeypatch):
    monkeypatch.setattr(models_cmd, "list_local_models", lambda host: [])
    monkeypatch.setattr(models_cmd, "endpoint_models", lambda endpoints: [])
    monkeypatch.setattr(models_cmd, "load_endpoints", lambda: {})
    monkeypatch.setattr(models_cmd.CredentialManager, "list_configured_providers", lambda self: [])
    result = CliRunner().invoke(app, ["models"])
    assert result.exit_code == 1
    assert "No model is available" in result.output


def test_the_real_key_store_with_no_keys_offers_only_the_local_and_server_models():
    from anka.cli.credentials import CredentialManager

    found = models_cmd.entries(CredentialManager())
    assert {item["source"] for item in found} == {"server", "local"}
