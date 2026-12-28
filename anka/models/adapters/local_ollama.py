# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Model Adapter - Local Ollama Models
"""

import json
import logging
from typing import Any, Callable, Dict, List, Optional

from anka.models.adapters.chat_format import chat_messages, chat_tools, read_tool_calls
from anka.models.adapters.http import (
    EmptyReplyError,
    ProviderError,
    _request_json,
    get_json,
    post_json,
    post_json_now,
    raise_stream_error,
    stream_json,
)
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.local_ollama")


# Many tools write local models as "ollama/qwen3:4b"; Ollama itself does not.
# Ollama frees a model this long after its last request, so memory comes back by itself.
KEEP_ALIVE = "10m"
LOCAL_PREFIX = "ollama/"
# Only this machine: a completion sent to another host would leave the computer.
LOCAL_HOST = "http://localhost:11434"


def load_model(model: str, host: str, timeout: float = 120.0) -> bool:
    """Ask the server to load a model with no prompt: no answer and no cost; False if it failed."""
    payload = {
        "model": model.removeprefix(LOCAL_PREFIX),
        "prompt": "",
        "stream": False,
        "keep_alive": KEEP_ALIVE,
    }
    try:
        _request_json(f"{host.rstrip('/')}/api/generate", {}, payload, timeout)
    except ProviderError:
        return False
    return True


def complete_once(model: str, prompt: str, timeout: float = 2.0, max_tokens: int = 48) -> str:
    """One short answer from a model on this computer, not streamed and kept nowhere.

    Only the local server is asked; thinking is off, so the time goes into the answer. Returns
    "" when the server does not answer in time or refuses.
    """
    payload = {
        "model": model.removeprefix(LOCAL_PREFIX),
        "prompt": prompt,
        "stream": False,
        "think": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"temperature": 0, "num_predict": max_tokens, "stop": ["\n\n"]},
    }
    try:
        reply = _request_json(f"{LOCAL_HOST}/api/generate", {}, payload, timeout)
    except (ProviderError, OSError, ValueError, TypeError):
        return ""
    return str(reply.get("response") or "")


def list_local_models(host: str = "http://localhost:11434", timeout: float = 5.0) -> List[str]:
    """Return installed chat models, or an empty list: those that can use tools come first,
    then the most recently modified.

    A stopped server refuses at once; only one that is busy generating is slow.
    """
    try:
        models = get_json(f"{host.rstrip('/')}/api/tags", timeout=timeout).get("models", [])
        # Embedding models cannot chat. Older servers do not say what a model can do.
        able = [
            (str(model["name"]), model.get("capabilities") or ["completion", "tools"])
            for model in models
        ]
        chat = [(name, can) for name, can in able if "completion" in can]
        # The first one stands in for others, and work needs tools. Sorting keeps the order.
        return [name for name, _can in sorted(chat, key=lambda item: "tools" not in item[1])]
    except (ProviderError, ValueError, KeyError, TypeError):
        return []


def local_embedding_model(
    host: str = "http://localhost:11434", timeout: float = 5.0
) -> Optional[str]:
    """Return an installed model that makes embeddings, or None when there is none."""
    try:
        models = get_json(f"{host.rstrip('/')}/api/tags", timeout=timeout).get("models", [])
    except (ProviderError, ValueError, KeyError, TypeError):
        return None
    for model in models:
        if isinstance(model, dict) and "embedding" in (model.get("capabilities") or []):
            return str(model["name"])
    return None


def embed_texts(
    model: str, texts: List[str], host: str = "http://localhost:11434", timeout: float = 60.0
) -> List[List[float]]:
    """Return one vector per text. Raises ValueError when the answer does not fit the question."""
    data = post_json_now(
        f"{host.rstrip('/')}/api/embed", {}, {"model": model, "input": texts}, timeout=timeout
    )
    vectors = data.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ValueError("The model gave a different number of vectors")
    if not all(
        isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v) for v in vectors
    ):
        raise ValueError("The model gave a vector that is not a list of numbers")
    return [[float(x) for x in v] for v in vectors]


class OllamaAdapter(ModelAdapter):
    """Adapter for local models via Ollama (zero API monetary cost)."""

    def __init__(
        self, model_name: str = "llama3.3:70b", host: str = "http://localhost:11434"
    ) -> None:
        super().__init__(model_name.removeprefix(LOCAL_PREFIX), api_key=None)
        self.host = host

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=32_000,
            max_output_tokens=4096,
            input_cost_per_1m=0.0,
            output_cost_per_1m=0.0,
            speed_tier="medium",
            reasoning_score=0.82,
        )

    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        timeout_seconds: float = 60.0,
    ) -> ModelResponse:
        payload_messages = chat_messages(messages, system_prompt)
        for entry in payload_messages:
            if isinstance(entry["content"], list):  # Pictures go beside the text.
                text, *pictures = entry["content"]
                entry["content"] = text["text"]
                entry["images"] = [
                    picture["image_url"]["url"].partition("base64,")[2] for picture in pictures
                ]
            entry["content"] = entry["content"] or ""
            for call in entry.get("tool_calls", []):
                # Ollama takes the arguments as an object, not as encoded JSON.
                call["function"]["arguments"] = json.loads(call["function"]["arguments"])
        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": payload_messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens or 2048,
                # Ollama's small default silently drops the start of long prompts. One size for
                # every request: a size that changes makes Ollama load the model again.
                "num_ctx": self.capabilities().max_context_window,
            },
        }
        if tools:
            payload["tools"] = chat_tools(tools)
        if self.schema is not None:  # The answer's shape is forced, and thinking aloud is no help.
            payload["format"] = self.schema
        if self.effort:
            # A level for models that have levels; others fall back to how they think.
            payload["think"] = self.effort
        elif self.schema is not None and not self.think_refused:
            payload["think"] = False
        self.sent_effort = "think" in payload

        url = f"{self.host.rstrip('/')}/api/chat"
        try:
            result = await self._ask(url, payload, timeout_seconds)
        except ProviderError as exc:
            # Short of memory, the model's server breaks and refuses every request from then on
            # until the model is loaded anew.
            if "compute error" not in str(exc).lower():
                raise
            unload = {"model": self.model_name, "keep_alive": 0}
            await post_json(f"{self.host.rstrip('/')}/api/generate", {}, unload, timeout=30.0)
            result = await self._ask(url, payload, timeout_seconds)
        reply = result.get("message", {})
        calls = read_tool_calls(reply)
        content = reply.get("content") or ""
        if not isinstance(content, str) or not (content or calls):
            raise EmptyReplyError("Ollama returned no text content", result.get("done_reason"))
        input_tokens = int(result.get("prompt_eval_count", 0))
        output_tokens = int(result.get("eval_count", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=0.0,
            model_name=self.model_name,
            tool_calls=calls,
            finish_reason=str(result.get("done_reason") or "stop"),
            raw_response=result,
        )

    async def _ask(self, url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        if self.on_stream is None:
            return await post_json(url, {}, payload, timeout=timeout)
        return await self._stream(url, payload, self.on_stream, timeout)

    @staticmethod
    async def _stream(
        url: str,
        payload: Dict[str, Any],
        emit: Callable[[str, str], None],
        timeout: float,
    ) -> Dict[str, Any]:
        text: List[str] = []
        calls: List[Dict[str, Any]] = []
        final: Dict[str, Any] = {}

        def on_chunk(chunk: Dict[str, Any]) -> None:
            raise_stream_error(chunk)
            message = chunk.get("message") or {}
            if message.get("thinking"):
                emit("reasoning", message["thinking"])
            if message.get("content"):
                text.append(message["content"])
                emit("text", message["content"])
            for call in message.get("tool_calls") or []:
                calls.append(call)
                function = call.get("function") or {}
                emit("tool", str(function.get("name", "")))
                emit("tool_input", json.dumps(function.get("arguments") or {}))
            if chunk.get("done"):
                final.update(chunk)

        await stream_json(url, {}, {**payload, "stream": True}, on_chunk, timeout=timeout)
        if not final:
            raise ProviderError("Ollama closed the stream before the reply was complete")
        return {**final, "message": {"content": "".join(text), "tool_calls": calls}}
