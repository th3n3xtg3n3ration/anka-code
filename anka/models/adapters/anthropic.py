# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Model Adapter - Anthropic Claude
"""

import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from anka.models.adapters.chat_format import ASSISTANT_ROLES, native_content, tool_call
from anka.models.adapters.http import (
    EmptyReplyError,
    ProviderError,
    post_json,
    raise_stream_error,
    stream_json,
)
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.models.fast import FAST_BETA, fast_cost, fast_price
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.anthropic")


API_URL = "https://api.anthropic.com/v1/messages"
# Claude on Google Cloud Vertex AI, from the Vertex docs for Claude: the publisher is anthropic, the
# model is in the URL, and the body names the version of the API with anthropic_version.
VERTEX_VERSION = "vertex-2023-10-16"
MIN_OUTPUT_TOKENS = 16_000

# The models Anthropic lists for output_config.effort; earlier ones reject the field.
TAKES_EFFORT = re.compile(
    r"claude-(?:(?:fable|mythos|opus|sonnet|haiku)-[5-9]|mythos-preview|opus-4-[5-8]|sonnet-4-6)"
)

# What a cache read costs, as a share of the input price, from the Anthropic pricing page
# ("Cache hits and refreshes", footnotes 1 and 2, and "All other models use the standard 0.1x").
CACHE_READ_FACTOR = {
    "claude-fable-5-2": 0.025,
    "claude-mythos-5-2": 0.025,
    "claude-fable-5-1": 0.025,
    "claude-mythos-5-1": 0.025,
    "claude-opus-5-6": 0.05,
    "claude-opus-5-5": 0.05,
    "claude-sonnet-5-6": 0.05,
    "claude-sonnet-5-5": 0.05,
}


def cache_read_factor(model: str) -> float:
    return CACHE_READ_FACTOR.get(model, 0.1)


# Names accepted by earlier Anka releases; the API no longer serves them.
RETIRED_MODELS = {
    "claude-3-5-sonnet": "claude-sonnet-5-6",
    "claude-3-opus": "claude-opus-5-6",
    "claude-3-haiku": "claude-haiku-5-5",
}


def _pictures(message: AnkaMessage) -> List[Dict[str, Any]]:
    return [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": image["media_type"],
                "data": image["data"],
            },
        }
        for image in message.metadata.get("images") or []
    ]


class AnthropicAdapter(ModelAdapter):
    """Adapter for Anthropic Claude API (Claude Sonnet, Opus, and Haiku)."""

    def __init__(
        self,
        model_name: str = "claude-sonnet-5-6",
        api_key: Optional[str] = None,
        vertex: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(model_name, api_key or os.environ.get("ANTHROPIC_API_KEY"))
        # Set for Vertex: a bearer token, a project and a region; the key is then not used.
        self.vertex = vertex
        # Tests point this at a stand-in; the real service is https only.
        self.vertex_base = "https://{region}-aiplatform.googleapis.com"

    def capabilities(self) -> ModelCapabilities:
        if "opus" in self.model_name:
            input_cost, output_cost, speed, score = 4.0, 20.0, "medium", 0.98
        elif "haiku" in self.model_name:
            input_cost, output_cost, speed, score = 0.1, 0.5, "fast", 0.85
        else:
            input_cost, output_cost, speed, score = 2.0, 10.0, "fast", 0.95
        return ModelCapabilities(
            max_context_window=1_000_000,
            max_output_tokens=128_000,
            input_cost_per_1m=input_cost,
            output_cost_per_1m=output_cost,
            speed_tier=speed,
            reasoning_score=score,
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
        if not self.api_key and not self.vertex:
            raise RuntimeError("Anthropic API key is not configured")

        payload: Dict[str, Any] = {
            "model": RETIRED_MODELS.get(self.model_name, self.model_name),
            "messages": self._messages(messages),
            # Thinking is always on and counts toward this limit, so a small value
            # can end the turn before any text. Sampling parameters are rejected.
            "max_tokens": max(max_tokens or 0, MIN_OUTPUT_TOKENS),
        }
        self.sent_effort = bool(self.effort and TAKES_EFFORT.match(payload["model"]))
        if self.sent_effort:
            payload["output_config"] = {"effort": self.effort}
        if system_prompt:
            payload["system"] = system_prompt
        if tools:
            payload["tools"] = [
                {
                    "name": tool["name"],
                    "description": tool["description"],
                    "input_schema": tool["parameters"],
                }
                for tool in tools
            ]
            # An agent resends a growing conversation; the unchanged part is cached.
            payload["cache_control"] = {"type": "ephemeral"}

        url = API_URL
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        model = payload["model"]
        if self.vertex:
            payload.pop("model")
            payload["anthropic_version"] = VERTEX_VERSION
            # The token is sent as a header only; Anka keeps it nowhere.
            headers = {"Authorization": f"Bearer {self.vertex['token']}"}
            path = (
                f"{self.vertex_base.format(region=self.vertex['region'])}/v1/projects/"
                f"{self.vertex['project']}/locations/{self.vertex['region']}/publishers/anthropic/models/"
                f"{quote(model, safe='')}"
            )
            url = f"{path}:rawPredict"
        # Fast mode is a paid option of some models, and Google sets its own prices on Vertex: it
        # is sent to Anthropic only. The price is taken from the reply's usage.
        self.sent_speed = not self.vertex and self.speed == "fast" and fast_price(model) is not None
        if self.sent_speed:
            payload["speed"] = "fast"
            headers["anthropic-beta"] = FAST_BETA
        if self.on_stream is not None:
            stream_url = url.replace(":rawPredict", ":streamRawPredict") if self.vertex else url
            result = await self._stream(
                headers, payload, self.on_stream, timeout_seconds, url=stream_url
            )
        else:
            try:
                result = await post_json(url, headers, payload, timeout=timeout_seconds)
            except ProviderError as exc:
                if self.vertex and exc.status == 401:
                    raise ProviderError(
                        "The Vertex token is expired or not valid. Get a new one with "
                        "gcloud auth print-access-token and set GOOGLE_CLOUD_ACCESS_TOKEN",
                        status=401,
                        retryable=False,
                    ) from exc
                raise
        if result.get("stop_reason") == "refusal":
            raise RuntimeError("Anthropic declined this request (stop_reason: refusal)")
        blocks = result.get("content", [])
        content = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        calls = [
            {
                **tool_call(block.get("name"), block.get("input"), block.get("id")),
                **({"error": block["_error"]} if block.get("_error") else {}),
            }
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "tool_use"
        ]
        if not content and not calls:
            raise EmptyReplyError("Anthropic returned no text content", result.get("stop_reason"))
        usage = result.get("usage", {})
        fresh = int(usage.get("input_tokens", 0))
        written = int(usage.get("cache_creation_input_tokens") or 0)
        cached = int(usage.get("cache_read_input_tokens") or 0)
        input_tokens = fresh + written + cached
        output_tokens = int(usage.get("output_tokens", 0))
        # Cache writes cost a quarter more than plain input, reads a tenth of it.
        billed_input = round(fresh + 1.25 * written + cache_read_factor(model) * cached)
        # Only an answer the usage marks as fast is billed at fast prices.
        fast = fast_cost(model, billed_input, output_tokens)
        billed = usage.get("speed") == "fast" and fast is not None
        details = usage.get("output_tokens_details")
        thinking = details.get("thinking_tokens") if isinstance(details, dict) else 0
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            # Google sets the prices of Claude on Vertex, and Anka does not know them: unknown there.
            cost_usd=0.0
            if self.vertex
            else (fast if billed else self.calculate_cost(billed_input, output_tokens)),
            cost_known=False if self.vertex else None,
            model_name=self.model_name,
            finish_reason=str(result.get("stop_reason") or "stop"),
            raw_response=result,
            tool_calls=calls,
            thinking_tokens=int(thinking or 0),
            native={
                "provider": "anthropic",
                "content": [
                    {key: value for key, value in block.items() if key != "_error"}
                    for block in blocks
                ],
            },
        )

    @staticmethod
    def _messages(messages: List[AnkaMessage]) -> List[Dict[str, Any]]:
        """Group tool results with what follows them; send own turns back unchanged."""
        result: List[Dict[str, Any]] = []
        for message in messages:
            role = message.role.value
            if role in ASSISTANT_ROLES:
                native = native_content(message, "anthropic")
                calls = message.metadata.get("tool_calls") or []
                if native is None and not calls:
                    result.append({"role": "assistant", "content": message.content})
                    continue
                if native is None:
                    native = [{"type": "text", "text": message.content}] if message.content else []
                    native += [
                        {
                            "type": "tool_use",
                            "id": call["id"],
                            "name": call["name"],
                            "input": call["arguments"],
                        }
                        for call in calls
                    ]
                result.append({"role": "assistant", "content": native})
            elif role == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": message.metadata.get("tool_call_id", ""),
                    "content": message.content,
                    "is_error": bool(message.metadata.get("is_error")),
                }
                if (
                    result
                    and result[-1]["role"] == "user"
                    and isinstance(result[-1]["content"], list)
                ):
                    result[-1]["content"].append(block)
                else:
                    result.append({"role": "user", "content": [block]})
            elif (
                result and result[-1]["role"] == "user" and isinstance(result[-1]["content"], list)
            ):
                result[-1]["content"] += _pictures(message)
                result[-1]["content"].append({"type": "text", "text": message.content})
            elif message.metadata.get("images"):
                text = {"type": "text", "text": message.content}
                result.append({"role": "user", "content": [*_pictures(message), text]})
            else:
                result.append({"role": "user", "content": message.content})
        return result

    @staticmethod
    async def _stream(
        headers: Dict[str, str],
        payload: Dict[str, Any],
        emit: Callable[[str, str], None],
        timeout: float,
        url: str = API_URL,
    ) -> Dict[str, Any]:
        blocks: Dict[int, Dict[str, Any]] = {}
        inputs: Dict[int, str] = {}
        usage: Dict[str, Any] = {}
        end: Dict[str, Any] = {}

        def on_chunk(chunk: Dict[str, Any]) -> None:
            raise_stream_error(chunk)
            kind = chunk.get("type")
            index = int(chunk.get("index", 0))
            if kind == "message_start":
                usage.update(chunk.get("message", {}).get("usage") or {})
            elif kind == "content_block_start":
                blocks[index] = dict(chunk.get("content_block") or {})
                if blocks[index].get("type") == "tool_use":
                    inputs[index] = ""
                    emit("tool", str(blocks[index].get("name", "")))
                else:
                    emit("reasoning", "")
            elif kind == "content_block_delta":
                delta = chunk.get("delta", {})
                block = blocks.setdefault(index, {"type": "text", "text": ""})
                if delta.get("type") == "text_delta":
                    block["text"] = block.get("text", "") + delta["text"]
                    emit("text", delta["text"])
                elif delta.get("type") == "thinking_delta":
                    block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
                    # Often empty, but it shows that the model is still working.
                    emit("reasoning", delta.get("thinking", ""))
                elif delta.get("type") == "signature_delta":
                    block["signature"] = delta.get("signature", "")
                elif delta.get("type") == "input_json_delta":
                    inputs[index] = inputs.get(index, "") + delta.get("partial_json", "")
                    emit("tool_input", delta.get("partial_json", ""))
            elif kind == "message_delta":
                usage.update(chunk.get("usage") or {})
                end.update(chunk.get("delta") or {})
            elif kind == "ping":
                emit("reasoning", "")

        await stream_json(url, headers, {**payload, "stream": True}, on_chunk, timeout=timeout)
        if not end.get("stop_reason"):
            raise ProviderError("Anthropic closed the stream before the reply was complete")
        for index, raw in inputs.items():
            try:
                blocks[index]["input"] = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                blocks[index]["input"] = {}
                blocks[index]["_error"] = "the arguments were cut off before they were complete"
        return {
            "content": [block for _index, block in sorted(blocks.items())],
            "usage": usage,
            "stop_reason": end["stop_reason"],
        }
