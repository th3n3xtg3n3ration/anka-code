# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Bedrock and Vertex models go through the same gateway as the rest: the privacy setting holds for them."""

import pytest

from anka.gateway import GatewayRequest, retention
from anka.gateway.router import PrivacyError
from anka.workspace import config_root
from tests.unit.test_free_sources import ALL_KEYS, gateway_with

NEW = ["bedrock/anthropic.claude-x-v1:0", "vertex/gemini-2.5-flash"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    config = tmp_path / "home"
    config.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    return config


def set_privacy(text):
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("model", NEW)
async def test_a_refused_provider_is_not_sent_to_from_the_gateway(home, monkeypatch, model):
    set_privacy("privacy:\n  hosted: no_data_kept\n")
    assert retention.from_file(config_root() / "anka.yaml")[0] == "no_data_kept"
    gateway, seen = gateway_with(monkeypatch, agreed=(), **ALL_KEYS)
    with pytest.raises(PrivacyError) as error:
        await gateway.execute_request(GatewayRequest(model_name=model, prompt="hello"))
    assert "privacy.hosted" in str(error.value)
    assert seen == []  # Refused before any adapter is built or any request is made.


@pytest.mark.parametrize("model", NEW)
async def test_the_same_model_is_sent_when_the_setting_allows_it(home, monkeypatch, model):
    # The positive control: the refusal above is the setting's doing, not the route's. The variables
    # are stand-ins of the standard names; nothing real is read or sent.
    for name, value in {
        "AWS_ACCESS_KEY_ID": "test-id",
        "AWS_SECRET_ACCESS_KEY": "test-secret",
        "AWS_REGION": "us-east-1",
        "GOOGLE_CLOUD_ACCESS_TOKEN": "test-token",
        "GOOGLE_CLOUD_PROJECT": "test-project",
        "GOOGLE_CLOUD_REGION": "europe-west4",
    }.items():
        monkeypatch.setenv(name, value)
    set_privacy("privacy:\n  hosted: any\n")
    gateway, seen = gateway_with(monkeypatch, agreed=(), **ALL_KEYS)
    response = await gateway.execute_request(GatewayRequest(model_name=model, prompt="hello"))
    assert response.text == "ok"
    assert [name for name, _messages, _tools in seen] == [model]
