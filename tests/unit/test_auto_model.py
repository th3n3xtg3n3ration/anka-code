# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/model auto: a free source or a model on this computer for each request, never a paid one."""

import pytest

from anka.cli import shell
from anka.cli.credentials import Credentials
from anka.gateway import router
from anka.gateway.router import AUTO, FREE_MODEL, auto_model, request_kind, save_model

LOCAL = "qwen3:4b"
PAID = "claude-sonnet-5-6"


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: [LOCAL])


def keys(**values):
    """The real class, with only the keys the test names."""
    return Credentials(**values)


def test_work_takes_the_free_source_first(local):
    assert auto_model(keys(openrouter_api_key="test-key"), "work") == FREE_MODEL


def test_a_short_question_takes_the_local_model_first(local):
    creds = keys(openrouter_api_key="test-key")
    assert auto_model(creds, "quick") == LOCAL


def test_a_short_question_without_a_local_model_takes_the_free_source(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    assert auto_model(keys(openrouter_api_key="test-key"), "quick") == FREE_MODEL


def test_a_paid_key_alone_is_never_picked(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    creds = keys(anthropic_api_key="test-key")
    with pytest.raises(RuntimeError, match="no free or local model"):
        auto_model(creds, "work")
    assert auto_model(creds, "work", strict=False) == FREE_MODEL


def test_the_request_kind_follows_length_and_mode():
    assert request_kind("ask", "what is x?") == "quick"
    assert request_kind("ask", "x" * 500) == "work"
    assert request_kind("auto", "what is x?") == "work"
    assert request_kind("plan", "what is x?") == "work"


def test_the_saved_choice_is_read_and_resolved_to_a_free_model(local):
    save_model(AUTO)
    assert router.saved_model() == AUTO
    assert router.auto_wanted("")
    assert router.resolve_default_model(keys(openrouter_api_key="test-key")) == FREE_MODEL


def test_the_console_picks_per_request_and_stops_when_nothing_is_free(local, monkeypatch):
    class Stub:
        model_override = AUTO
        agent = type("Agent", (), {"escalate_to": ""})()

        def __init__(self, creds):
            self.cred_mgr = type("Manager", (), {"load_credentials": lambda _s: creds})()

        def _easy_models(self, text):  # Off unless the user turned easy_first on.
            return None

    shell_method = shell.AnkaInteractiveShell._model_for_request
    creds = keys(openrouter_api_key="test-key")
    assert shell_method(Stub(creds), "ask", "what is x?") == LOCAL
    assert shell_method(Stub(creds), "auto", "fix the file") == FREE_MODEL
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    paid = Stub(keys(anthropic_api_key="test-key"))
    with pytest.raises(RuntimeError, match="no free or local model"):
        shell_method(paid, "auto", "fix the file")
