# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Hosted models are chosen only from providers that keep nothing, when the user says so.

Who could abuse it: a project (its files cannot set the privacy setting or the providers' answers),
a model (it does not choose the provider), a config file with wrong words (rejected, not guessed),
and a provider nobody has said anything about (not offered while the setting is on). Local models
never leave the computer, so they stay offered.
"""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from anka.cli import shell
from anka.cli.config.manager import PrivacyConfig
from anka.gateway import retention


@pytest.fixture(autouse=True)
def no_shipped(monkeypatch):
    monkeypatch.setattr(retention, "SHIPPED", {})


def test_every_provider_is_offered_while_the_setting_says_any():
    assert retention.allowed("openai", "any", {})
    assert retention.allowed("openai", "any", {"openai": "keeps"})


def test_only_a_provider_that_keeps_nothing_is_offered_with_the_setting():
    settings = {"openai": "keeps", "groq": "does_not_keep"}
    assert retention.allowed("groq", "no_data_kept", settings)
    assert not retention.allowed("openai", "no_data_kept", settings)


def test_a_provider_nobody_has_stated_about_is_not_offered_with_the_setting():
    assert not retention.allowed("someone", "no_data_kept", {})


def test_a_local_model_is_always_offered_because_nothing_leaves_the_computer():
    assert retention.allowed("ollama", "no_data_kept", {})


def test_a_model_without_a_provider_name_is_not_offered_with_the_setting():
    assert not retention.allowed("", "no_data_kept", {})
    assert retention.allowed("", "any", {})


def test_a_shipped_answer_counts_when_the_user_has_said_nothing(monkeypatch):
    monkeypatch.setattr(retention, "SHIPPED", {"acme": "does_not_keep"})
    assert retention.allowed("acme", "no_data_kept", {})
    assert not retention.allowed(
        "acme", "no_data_kept", {"acme": "keeps"}
    )  # The user's own word wins.


def test_the_label_says_who_answered_or_that_nobody_has():
    assert "your setting" in retention.label("openai", {"openai": "keeps"})
    assert "unknown" in retention.label("openai", {})


def test_the_privacy_settings_default_to_any_and_reject_other_words():
    assert PrivacyConfig().hosted == "any" and PrivacyConfig().providers == {}
    with pytest.raises(ValidationError):
        PrivacyConfig(hosted="maybe")
    with pytest.raises(ValidationError):
        PrivacyConfig(providers={"openai": "probably"})


def test_the_console_offers_only_the_allowed_models(monkeypatch):
    gateway = SimpleNamespace(
        endpoints={},
        SUPPORTED_MODELS={"gpt-x": "openai", "llama-x": "groq"},
        resolve_provider_for_model=lambda model: {"gpt-x": "openai", "llama-x": "groq"}.get(
            model, "ollama"
        ),
    )
    cfg = SimpleNamespace(
        privacy=PrivacyConfig(hosted="no_data_kept", providers={"groq": "does_not_keep"})
    )
    fake = SimpleNamespace(
        cred_mgr=SimpleNamespace(list_configured_providers=lambda: ["openai", "groq"]),
        gateway=gateway,
        cfg=cfg,
        _local_models=lambda: ["local-x"],
    )
    monkeypatch.setattr(shell, "endpoint_models", lambda endpoints: [])
    assert list(shell.AnkaInteractiveShell._usable_models(fake)) == ["llama-x", "local-x"]
    cfg.privacy = PrivacyConfig()
    assert list(shell.AnkaInteractiveShell._usable_models(fake)) == [
        "gpt-x",
        "llama-x",
        "local-x",
    ]
