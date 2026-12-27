# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Model Adapter - Google Gemini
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
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.google")

# What Google's own table gives the 2.5 models for low, medium and high.
THINKING_BUDGETS = {"low": 1_024, "medium": 8_192, "high": 24_576}
# These have no thinking to set, and reject the field.
NO_THINKING = re.compile(r"gemini-(?:1\.|2\.0)")


def _declaration(tool: Dict[str, Any]) -> Dict[str, Any]:
    """Foreign tools may use all of JSON Schema, which has a field of its own."""
    if not tool["name"].startswith("mcp__"):
        return dict(tool)
    declaration = {key: value for key, value in tool.items() if key != "parameters"}
    return {**declaration, "parametersJsonSchema": tool["parameters"]}


VERTEX_PREFIX = "vertex/"


def vertex_from_environment() -> Optional[Dict[str, str]]:
    """Google Cloud's own variables: a token from `gcloud auth print-access-token`, a project and a region."""
    token = os.environ.get("GOOGLE_CLOUD_ACCESS_TOKEN", "")
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
    region = os.environ.get("GOOGLE_CLOUD_REGION") or os.environ.get("GOOGLE_CLOUD_LOCATION", "")
    if not (token and project and region):
        return None
    return {"token": token, "project": project, "region": region}


class GoogleAdapter(ModelAdapter):
    """Adapter for Google Gemini API (Gemini 2.5 Pro, Gemini 2.5 Flash), and Gemini on Vertex."""

    def __init__(
        self,
        model_name: str = "gemini-2.5-flash",
        api_key: Optional[str] = None,
        vertex: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(model_name, api_key or os.environ.get("GEMINI_API_KEY"))
        # Set for Vertex: a bearer token, a project and a region; the key is then not used.
        self.vertex = vertex
        # Tests point this at a stand-in; the real service is https only.
        self.vertex_base = "https://{region}-aiplatform.googleapis.com"

    def capabilities(self) -> ModelCapabilities:
        if "pro" in self.model_name:
            return ModelCapabilities(
                max_context_window=2_000_000,
                max_output_tokens=8192,
                input_cost_per_1m=1.25,
                output_cost_per_1m=10.0,
                speed_tier="medium",
                reasoning_score=0.94,
            )
        # Default: Gemini 2.5 Flash
        return ModelCapabilities(
            max_context_window=1_000_000,
            max_output_tokens=8192,
            input_cost_per_1m=0.15,
            output_cost_per_1m=0.60,
            speed_tier="fast",
            reasoning_score=0.88,
        )

    def _thinking(self) -> Dict[str, Any]:
        """Say the effort as this generation takes it: a budget, a level, or not at all."""
        if self.effort not in THINKING_BUDGETS or NO_THINKING.search(self.model_name):
            return {}
        if "gemini-2.5" in self.model_name:
            return {"thinkingBudget": THINKING_BUDGETS[self.effort]}
        return {"thinkingLevel": self.effort}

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
            raise RuntimeError("Gemini API key is not configured")

        payload: Dict[str, Any] = {
            "contents": self._contents(messages),
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens or 2048,
            },
        }
        thinking = self._thinking()
        self.sent_effort = bool(thinking)
        if thinking:
            payload["generationConfig"]["thinkingConfig"] = thinking
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        if tools:
            payload["tools"] = [{"functionDeclarations": [_declaration(tool) for tool in tools]}]
        if self.vertex:
            url = (
                f"{self.vertex_base.format(region=self.vertex['region'])}/v1/projects/"
                f"{self.vertex['project']}/locations/{self.vertex['region']}/publishers/google/models/"
                f"{quote(self.model_name, safe='')}"
            )
            # The token is sent as a header only; it is not kept anywhere by Anka.
            headers = {"Authorization": f"Bearer {self.vertex['token']}"}
        else:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{quote(self.model_name, safe='')}"
            )
            # A header keeps the key out of URLs, which end up in logs and errors.
            headers = {"x-goog-api-key": self.api_key}
        try:
            if self.on_stream is not None:
                result = await self._stream(url, headers, payload, self.on_stream, timeout_seconds)
            else:
                result = await post_json(
                    f"{url}:generateContent", headers, payload, timeout=timeout_seconds
                )
        except ProviderError as exc:
            if self.vertex and exc.status == 401:
                raise ProviderError(
                    "The Vertex token is expired or not valid. Get a new one with "
                    "gcloud auth print-access-token and set GOOGLE_CLOUD_ACCESS_TOKEN",
                    status=401,
                    retryable=False,
                ) from exc
            raise
        candidates = result.get("candidates", [])
        if not candidates or not isinstance(candidates[0], dict):
            raise RuntimeError("Gemini returned no candidates")
        parts = candidates[0].get("content", {}).get("parts", [])
        content = "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and not part.get("thought")
        )
        calls = [
            tool_call(part["functionCall"].get("name"), part["functionCall"].get("args"))
            for part in parts
            if isinstance(part, dict) and part.get("functionCall")
        ]
        if not content and not calls:
            raise EmptyReplyError(
                "Gemini returned no text content", candidates[0].get("finishReason")
            )
        usage = result.get("usageMetadata", {})
        input_tokens = int(usage.get("promptTokenCount", 0))
        output_tokens = sum(
            int(usage.get(kind) or 0) for kind in ("candidatesTokenCount", "thoughtsTokenCount")
        )
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            # Vertex sets its own prices, which Anka does not know: the cost is unknown there.
            cost_usd=0.0 if self.vertex else self.calculate_cost(input_tokens, output_tokens),
            cost_known=False if self.vertex else None,
            model_name=self.model_name,
            finish_reason=str(candidates[0].get("finishReason") or "stop").lower(),
            raw_response=result,
            tool_calls=calls,
            native={"provider": "gemini", "content": parts},
            thinking_tokens=int(usage.get("thoughtsTokenCount") or 0),
        )

    @staticmethod
    def _contents(messages: List[AnkaMessage]) -> List[Dict[str, Any]]:
        contents: List[Dict[str, Any]] = []
        for message in messages:
            role = "model" if message.role.value in ASSISTANT_ROLES else "user"
            parts: List[Dict[str, Any]] = [{"text": message.content}]
            if role == "model":
                calls = message.metadata.get("tool_calls") or []
                native = native_content(message, "gemini")
                if native is not None:
                    parts = native
                elif calls:
                    parts = parts if message.content else []
                    parts += [
                        {"functionCall": {"name": call["name"], "args": call["arguments"]}}
                        for call in calls
                    ]
            elif message.role.value == "tool":
                name = message.metadata.get("name", "")
                parts = [
                    {"functionResponse": {"name": name, "response": {"result": message.content}}}
                ]
            for image in message.metadata.get("images") or []:
                data = {"mimeType": image["media_type"], "data": image["data"]}
                parts = [*parts, {"inlineData": data}]
            if contents and contents[-1]["role"] == role == "user":
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": role, "parts": list(parts)})
        return contents

    @staticmethod
    async def _stream(
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        emit: Callable[[str, str], None],
        timeout: float,
    ) -> Dict[str, Any]:
        parts: List[Dict[str, Any]] = []
        last: Dict[str, Any] = {}

        def on_chunk(chunk: Dict[str, Any]) -> None:
            raise_stream_error(chunk)
            if chunk.get("usageMetadata"):
                last["usage"] = chunk["usageMetadata"]
            for candidate in (chunk.get("candidates") or [])[:1]:
                for part in (candidate.get("content") or {}).get("parts") or []:
                    parts.append(part)  # Unmerged: a part may carry a signature.
                    if part.get("functionCall"):
                        emit("tool", str(part["functionCall"].get("name", "")))
                        emit("tool_input", json.dumps(part["functionCall"].get("args") or {}))
                    elif part.get("text"):
                        emit("reasoning" if part.get("thought") else "text", part["text"])
                last["finish"] = candidate.get("finishReason") or last.get("finish")

        await stream_json(
            f"{url}:streamGenerateContent?alt=sse", headers, payload, on_chunk, timeout=timeout
        )
        if not last.get("finish"):
            raise ProviderError("Gemini closed the stream before the reply was complete")
        return {
            "candidates": [{"content": {"parts": parts}, "finishReason": last["finish"]}],
            "usageMetadata": last.get("usage", {}),
        }
