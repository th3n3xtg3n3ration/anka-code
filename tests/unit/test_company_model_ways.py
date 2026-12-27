# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A rule's list of models holds for every way a model is called: pictures and speech directly,
and summaries, sub-agents and specialists through the gateway that all requests pass.

Who could abuse it: a picture or a transcription that uses a model the company did not allow,
sent to a server before anybody could refuse it. Each stand-in fails the test if it is reached.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.company import rules
from anka.company.rules import Layer, ModelRefused, Reading, Rules
from anka.gateway.base import GatewayRequest
from anka.gateway.router import AIGateway
from anka.models import images
from anka.voice import engines


@pytest.fixture
def only_other_models(monkeypatch):
    layer = Layer("company", Rules(models=["the-listed-model"]))
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: Reading([layer], [], []))


def test_a_picture_is_refused_before_the_server_is_reached(only_other_models, monkeypatch):
    def reached(*args, **kwargs):
        raise AssertionError("the picture server was reached")

    monkeypatch.setattr(images.urllib.request, "urlopen", reached)
    adapter = images.ImageAdapter("https://api.openai.com/v1", "gpt-image-1", "")
    with pytest.raises(ModelRefused, match="gpt-image-1"):
        adapter.generate("a red fox")
    with pytest.raises(ModelRefused, match="gpt-image-1"):
        adapter.edit(b"png", "make it blue")


def test_a_transcription_is_refused_before_the_speech_program_runs(only_other_models, monkeypatch):
    from anka.voice.engines import VoiceError

    def ran(*args, **kwargs):
        raise AssertionError("the speech program ran")

    monkeypatch.setattr(engines.subprocess, "run", ran)
    recogniser = SimpleNamespace(name="whisper.cpp", program="whisper")
    with pytest.raises(VoiceError, match="whisper-small"):
        engines.transcribe(Path("sound.wav"), recogniser, "small", "auto")


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["a summary", "a sub-agent", "a specialist"])
async def test_the_gateway_refuses_the_model_of_any_helper_before_anything_is_sent(
    only_other_models, monkeypatch, who
):
    class Creds:
        def load_credentials(self):
            return SimpleNamespace()

    gateway = AIGateway(credential_manager=Creds())

    async def never(*args, **kwargs):
        raise AssertionError(f"{who} was sent")

    monkeypatch.setattr(gateway, "_invoke_model_adapter", never)
    with pytest.raises(ModelRefused):
        await gateway.execute_request(GatewayRequest(prompt="x", model_name="some-model"))
