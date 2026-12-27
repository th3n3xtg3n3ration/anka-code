# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Amazon Bedrock through the Converse API, signed with SigV4 from the standard library.

Tools go as toolConfig; a call comes back as a toolUse block and its result goes out as a
toolResult block. A model that refuses tools makes the engine fall back to its text protocol,
as with other providers. The price is not known here, so an answer says its cost is unknown.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from anka.models.adapters.chat_format import tool_call
from anka.models.adapters.http import EmptyReplyError, ProviderError, post_json
from anka.models.adapters.sigv4 import sign
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage, MessageRole

BEDROCK_PREFIX = "bedrock/"
# Converse names a tool with at most 64 letters, digits, "_" and "-".
TOOL_NAME = re.compile(r"[a-zA-Z0-9_-]{1,64}")


def region_from_environment() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or ""


def keys_from_environment() -> Optional[Dict[str, str]]:
    """The standard AWS variables; nothing is stored by Anka. None when a key or the region is missing."""
    access = os.environ.get("AWS_ACCESS_KEY_ID", "")
    secret = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
    region = region_from_environment()
    if not (access and secret and region):
        return None
    return {
        "access_key": access,
        "secret_key": secret,
        "session_token": os.environ.get("AWS_SESSION_TOKEN", ""),
        "region": region,
    }


def tool_config(tools: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Anka's {"name", "description", "parameters"} as Converse's toolConfig."""
    specs = []
    for tool in tools:
        name = str(tool["name"])
        if not TOOL_NAME.fullmatch(name):
            raise ProviderError(f"Bedrock cannot take the tool name {name!r}", retryable=False)
        spec: Dict[str, Any] = {
            "name": name,
            "inputSchema": {"json": tool.get("parameters") or {"type": "object"}},
        }
        if tool.get("description"):
            spec["description"] = str(tool["description"])
        specs.append({"toolSpec": spec})
    return {"tools": specs}


def _blocks(message: AnkaMessage, native: bool) -> List[Dict[str, Any]]:
    """The content blocks of one message; without native tools, calls and results become text."""
    calls = message.metadata.get("tool_calls") or []
    if message.role is MessageRole.TOOL:
        result = {"text": message.content or ""}
        if native:
            return [
                {
                    "toolResult": {
                        "toolUseId": str(message.metadata.get("tool_call_id", "")),
                        "content": [result],
                        "status": "success",
                    }
                }
            ]
        return [{"text": f"Result of a tool call: {message.content}"}]
    blocks: List[Dict[str, Any]] = [{"text": message.content}] if message.content else []
    if message.role is MessageRole.ASSISTANT:
        for call in calls:
            if native:
                blocks.append(
                    {
                        "toolUse": {
                            "toolUseId": call["id"],
                            "name": call["name"],
                            "input": call["arguments"],
                        }
                    }
                )
            else:
                blocks.append({"text": f"Call {call['name']} with {json.dumps(call['arguments'])}"})
    return blocks or [{"text": " "}]


def _turns(messages: List[AnkaMessage], native: bool) -> List[Dict[str, Any]]:
    """Converse wants user and assistant turns that alternate; turns of one role are joined."""
    turns: List[Dict[str, Any]] = []
    for message in messages:
        role = "assistant" if message.role is MessageRole.ASSISTANT else "user"
        blocks = _blocks(message, native)
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": blocks})
    return turns


class BedrockAdapter(ModelAdapter):
    """Adapter for Bedrock models named as "bedrock/<model id>"."""

    def __init__(
        self,
        model_name: str,
        *,
        region: str,
        access_key: str,
        secret_key: str,
        session_token: str = "",
    ) -> None:
        super().__init__(model_name.removeprefix(BEDROCK_PREFIX), None)
        self.region = region
        self.access_key = access_key
        self.secret_key = secret_key
        self.session_token = session_token
        # Tests point this at a stand-in; the real service is https only.
        self.base_url = f"https://bedrock-runtime.{region}.amazonaws.com"

    def capabilities(self) -> ModelCapabilities:
        # The window is the common one for these models; the price is left unknown on purpose.
        return ModelCapabilities(
            max_context_window=200_000,
            max_output_tokens=4096,
            supports_tools=True,
            input_cost_per_1m=0.0,
            output_cost_per_1m=0.0,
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
        native = bool(tools)
        body: Dict[str, Any] = {
            "messages": _turns(messages, native),
            "inferenceConfig": {"maxTokens": max_tokens or 2048, "temperature": temperature},
        }
        if system_prompt:
            body["system"] = [{"text": system_prompt}]
        if native:
            body["toolConfig"] = tool_config(tools or [])
        url = f"{self.base_url}/model/{quote(self.model_name, safe='')}/converse"
        payload = json.dumps(body).encode("utf-8")
        headers = sign(
            "POST",
            url,
            payload,
            {"Content-Type": "application/json"},
            region=self.region,
            service="bedrock",
            access_key=self.access_key,
            secret_key=self.secret_key,
            session_token=self.session_token,
        )
        headers.pop("Content-Type", None)  # post_json sets it itself.
        reply = await post_json(url, headers, body, timeout=timeout_seconds)
        parts = (reply.get("output") or {}).get("message", {}).get("content") or []
        text = "".join(
            part.get("text", "") for part in parts if isinstance(part, dict) and "text" in part
        )
        calls = [
            tool_call(
                part["toolUse"].get("name"),
                part["toolUse"].get("input"),
                part["toolUse"].get("toolUseId"),
            )
            for part in parts
            if isinstance(part, dict) and "toolUse" in part
        ]
        if not text and not calls:
            raise EmptyReplyError("Bedrock answered without text", reply.get("stopReason"))
        usage = reply.get("usage") or {}
        return ModelResponse(
            content=text,
            tokens_input=int(usage.get("inputTokens") or 0),
            tokens_output=int(usage.get("outputTokens") or 0),
            cost_usd=0.0,
            cost_known=False,
            model_name=self.model_name,
            finish_reason=str(reply.get("stopReason") or "stop"),
            tool_calls=calls,
        )
