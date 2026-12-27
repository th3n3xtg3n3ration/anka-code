# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""privacy.hosted: a model whose provider may keep the data is not sent to, from any entry point.

Who could be misled: the free chain that moves to another source by itself (it must stop at a
refused one), and a settings file that cannot be read (the choice then counts as the stricter one).
"""

import pytest

from anka.gateway import GatewayRequest, free, retention, router
from anka.gateway.router import PrivacyError
from anka.workspace import config_root
from tests.unit.test_free_sources import ALL_KEYS, gateway_with


def models_of(provider):
    return [
        item.id for source in free.SOURCES if source.provider == provider for item in source.models
    ]


@pytest.fixture
def home(tmp_path, monkeypatch):
    config = tmp_path / "home"
    config.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    return config


def set_privacy(text):
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


def test_a_settings_file_that_cannot_be_read_counts_as_the_stricter_choice(home):
    set_privacy("privacy: [unclosed\n")
    assert retention.from_file(config_root() / "anka.yaml") == ("no_data_kept", {})


def test_no_settings_file_is_the_default_and_a_bad_choice_is_the_stricter(home):
    assert retention.from_file(config_root() / "anka.yaml") == ("any", {})
    set_privacy("privacy:\n  hosted: sometimes\n  providers:\n    groq: maybe\n")
    assert retention.from_file(config_root() / "anka.yaml") == ("no_data_kept", {})


async def test_a_model_of_a_refused_provider_is_not_sent_to_at_all(home, monkeypatch):
    set_privacy("privacy:\n  hosted: no_data_kept\n")
    gateway, seen = gateway_with(monkeypatch, agreed=(), **ALL_KEYS)
    with pytest.raises(PrivacyError) as error:
        await gateway.execute_request(
            GatewayRequest(model_name=models_of("groq")[0], prompt="hello")
        )
    assert "privacy.hosted" in str(error.value)
    assert seen == []


async def test_the_free_chain_does_not_move_to_a_refused_source(home, monkeypatch):
    # openrouter is the first source and is allowed, and it is used up; gemini and groq are not.
    set_privacy("privacy:\n  hosted: no_data_kept\n  providers:\n    openrouter: does_not_keep\n")
    gateway, seen = gateway_with(
        monkeypatch, failing=("openrouter/free",), agreed=("gemini", "groq"), **ALL_KEYS
    )
    with pytest.raises(RuntimeError, match="used up"):
        await gateway.execute_request(GatewayRequest(model_name=router.FREE_MODEL, prompt="hello"))
    asked = {name for name, _messages, _tools in seen}
    assert asked == {"openrouter/free"}
    assert not asked & set(models_of("gemini") + models_of("groq"))


async def test_the_same_chain_moves_on_to_the_next_source_without_the_setting(home, monkeypatch):
    # The control for the test above: with no setting the chain does move on, to gemini and groq.
    failing = ("openrouter/free", *models_of("gemini"))
    gateway, seen = gateway_with(
        monkeypatch, failing=failing, agreed=("gemini", "groq"), **ALL_KEYS
    )
    await gateway.execute_request(GatewayRequest(model_name=router.FREE_MODEL, prompt="hello"))
    assert {name for name, _m, _t in seen} & set(models_of("groq"))
