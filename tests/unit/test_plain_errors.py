# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A failed request in two plain sentences; a refused key is remembered; no model is named that is not there."""

from types import SimpleNamespace

import pytest

from anka.gateway import router
from anka.models import plain_errors, refusals
from anka.models.adapters.http import ProviderError


@pytest.fixture(autouse=True)
def fresh_run(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ANKA_MODEL", raising=False)
    monkeypatch.setattr(router, "load_endpoints", lambda: {})
    monkeypatch.setattr(router, "list_local_models", lambda host: [])
    refusals._refused.clear()
    yield
    refusals._refused.clear()


def creds(**keys):
    base = dict(
        openrouter_api_key="",
        anthropic_api_key="",
        openai_api_key="",
        deepseek_api_key="",
        gemini_api_key="",
        ollama_host="http://127.0.0.1:11434",
    )
    base.update(keys)
    return SimpleNamespace(**base)


def test_no_key_and_no_local_model_names_no_model():
    assert router.resolve_default_model(creds()) == ""


def test_a_local_model_that_is_there_is_named(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda host: ["gemma3:4b"])
    assert router.resolve_default_model(creds()) == "gemma3:4b"


def test_a_refused_key_is_not_chosen_again_in_this_run():
    key = creds(anthropic_api_key="test-value")
    assert router.resolve_default_model(key) == "claude-sonnet-5-6"
    refusals.refuse("anthropic", 401)
    assert router.resolve_default_model(key) == ""
    refusals.clear("anthropic")
    assert router.resolve_default_model(key) == "claude-sonnet-5-6"


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (401, "was refused"),
        (403, "does not allow this model"),
        (402, "no credit"),
        (429, "too many requests"),
        (404, "does not know the model"),
    ],
)
def test_each_status_has_one_meaning_and_one_help(status, words):
    meaning, help_line = plain_errors.explain(
        plain_errors.Failure(provider="anthropic", model="claude-x", status=status)
    )
    assert words in meaning
    assert help_line.endswith(".")
    assert "HTTP" not in meaning + help_line


def test_no_connection_names_the_local_server():
    meaning, _ = plain_errors.explain(
        plain_errors.Failure(provider="ollama", model="m", connection=True)
    )
    assert "Ollama is not answering" in meaning


def test_an_unknown_failure_keeps_its_raw_text():
    assert plain_errors.explain(plain_errors.Failure(provider="x", model="m", status=500)) is None


def test_a_provider_error_knows_its_status():
    error = ProviderError("Provider HTTP 401: invalid x-api-key", status=401, retryable=False)
    assert error.status == 401
