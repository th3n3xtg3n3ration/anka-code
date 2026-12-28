# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A local model whose server broke for want of memory is loaded anew, once."""

import pytest

from anka.models.adapters import local_ollama
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole

ASK = [AnkaMessage(MessageRole.USER, "hi")]


def serve(monkeypatch, *failures):
    left, posted = list(failures), []

    async def post_json(url, _headers, payload, timeout):
        posted.append((url.rsplit("/", 1)[1], payload.get("keep_alive")))
        if url.endswith("/api/chat") and left:
            raise ProviderError(left.pop(0), status=500)
        return {"message": {"content": "hello"}, "prompt_eval_count": 1, "eval_count": 1}

    monkeypatch.setattr(local_ollama, "post_json", post_json)
    return posted


async def test_after_a_compute_error_the_model_is_loaded_anew_and_asked_again(monkeypatch):
    posted = serve(monkeypatch, "HTTP 500: Compute error.")
    reply = await local_ollama.OllamaAdapter("qwen3:4b").complete(ASK)
    assert reply.content == "hello"
    assert [name for name, _keep in posted] == ["chat", "generate", "chat"]
    assert posted[1] == ("generate", 0)


async def test_a_second_compute_error_and_any_other_error_are_told(monkeypatch):
    posted = serve(monkeypatch, "Compute error", "Compute error")
    with pytest.raises(ProviderError):
        await local_ollama.OllamaAdapter("qwen3:4b").complete(ASK)
    assert len(posted) == 3
    posted = serve(monkeypatch, "model not found")
    with pytest.raises(ProviderError, match="not found"):
        await local_ollama.OllamaAdapter("qwen3:4b").complete(ASK)
    assert len(posted) == 1
