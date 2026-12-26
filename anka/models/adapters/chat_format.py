# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Translate Anka's messages and tools to the OpenAI-compatible wire format.

Anka keeps one provider-neutral shape. An assistant message carries its calls in
``metadata["tool_calls"]`` as ``{"id", "name", "arguments"}``; a tool message
names the call it answers in ``metadata["tool_call_id"]``. What a provider needs
back verbatim (such as signed reasoning) is kept in ``metadata["native"]``.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional, Sequence

from anka.protocols.messages import AnkaMessage

ASSISTANT_ROLES = {"agent", "assistant"}
# Sending the same again would end at the same place.
CUT_OFF = (
    "the arguments were cut off, probably at the limit for one answer. Send less at once: "
    "write a long file in several steps"
)


def tool_call(name: Any, arguments: Any, call_id: Any = None) -> Dict[str, Any]:
    """Return a normalized call; unusable arguments are reported in "error"."""
    call: Dict[str, Any] = {
        "id": str(call_id or f"call_{uuid.uuid4().hex[:12]}"),
        "name": str(name or ""),
        "arguments": {},
    }
    if isinstance(arguments, str):
        try:
            arguments = _parsed(arguments) if arguments.strip() else {}
        except json.JSONDecodeError as exc:
            call["error"] = _json_problem(exc)
            return call
    if isinstance(arguments, dict):
        call["arguments"] = arguments
    elif arguments is not None:
        call["error"] = "the arguments must be a JSON object"
    return call


def _parsed(text: str) -> Any:
    """Read JSON, forgiving what cannot mean anything else."""
    text = text.strip()
    # Not strict: line breaks inside of strings stand for themselves.
    value, end = json.JSONDecoder(strict=False).raw_decode(text)
    if text[end:].strip("}] \n\r\t"):
        raise json.JSONDecodeError("Extra data", text, end)
    if isinstance(value, str) and value.lstrip().startswith("{"):  # Encoded twice.
        return json.loads(value, strict=False)
    return value


def _json_problem(exc: json.JSONDecodeError) -> str:
    if exc.msg.startswith("Unterminated string") or exc.pos >= len(exc.doc.rstrip()):
        return CUT_OFF
    advice = "; write each backslash twice" if "escape" in exc.msg else ""
    near = exc.doc[max(0, exc.pos - 20) : exc.pos + 20]
    return f"the arguments are not valid JSON ({exc.msg} near {near!r}{advice})"


def native_content(message: AnkaMessage, provider: str) -> Optional[Any]:
    """Return what this provider sent earlier, to be sent back unchanged."""
    native = message.metadata.get("native") or {}
    return native.get("content") if native.get("provider") == provider else None


def chat_messages(
    messages: Sequence[AnkaMessage], system_prompt: Optional[str]
) -> List[Dict[str, Any]]:
    """Build the ``messages`` array."""
    result: List[Dict[str, Any]] = []
    if system_prompt:
        result.append({"role": "system", "content": system_prompt})
    for message in messages:
        role = message.role.value
        if role in ASSISTANT_ROLES:
            entry: Dict[str, Any] = {"role": "assistant", "content": message.content}
            calls = message.metadata.get("tool_calls")
            if calls:
                entry["content"] = message.content or None
                entry["tool_calls"] = [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                        },
                    }
                    for call in calls
                ]
            result.append(entry)
        elif role == "tool":
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": message.metadata.get("tool_call_id", ""),
                    "content": message.content,
                }
            )
        else:
            content: Any = message.content
            images = message.metadata.get("images")
            if images:
                content = [
                    {"type": "text", "text": message.content},
                    *(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{image['media_type']};base64,{image['data']}"
                            },
                        }
                        for image in images
                    ),
                ]
            result.append({"role": role, "content": content})
    return result


def chat_tools(tools: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build the ``tools`` array from ``{"name", "description", "parameters"}``."""
    return [{"type": "function", "function": dict(tool)} for tool in tools]


def reasoning_tokens(usage: Dict[str, Any]) -> int:
    """Return the thinking part of the completion tokens, where a provider reports it."""
    details = usage.get("completion_tokens_details")
    count = details.get("reasoning_tokens") if isinstance(details, dict) else 0
    return count if isinstance(count, int) and count > 0 else 0


def read_tool_calls(message: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize the calls of a completion message."""
    calls = []
    for item in message.get("tool_calls") or []:
        function = item.get("function") or {}
        calls.append(tool_call(function.get("name"), function.get("arguments"), item.get("id")))
    return calls
