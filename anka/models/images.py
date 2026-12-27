# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pictures made and edited by a provider or a local server the user chose.

Both speak the same small HTTP shape: POST /images/generations with JSON, POST /images/edits with
a picture, and an answer that holds the picture as base64. The key goes only to the OpenAI address
it is for; a local server must be on this computer, and no other address is ever asked.
"""

from __future__ import annotations

import base64
import json
import secrets
import urllib.request
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from anka.company import rules as company_rules
from anka.models.adapters.http import _OPENER, ProviderError, post_json_now

OPENAI_BASE = "https://api.openai.com/v1"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
TIMEOUT_S = 180.0
MAX_PROMPT = 1_000
MAX_PICTURE_BYTES = 20_000_000
SIZES = ("1024x1024", "1024x1536", "1536x1024", "auto")


class ImageError(RuntimeError):
    """A picture could not be made; the message says why, and nothing was saved."""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def adapter_for(provider: str, base_url: str, model: str, api_key: str = "") -> "ImageAdapter":
    """The adapter for the provider the user chose: "openai", or "local" for this computer."""
    if provider == "openai":
        return ImageAdapter(base_url or OPENAI_BASE, model, api_key)
    if provider == "local":
        if _host(base_url) not in LOCAL_HOSTS:
            raise ImageError("A local picture server must be on this computer: localhost")
        return ImageAdapter(base_url, model, "")
    raise ImageError("No picture provider is chosen: set images.provider")


class ImageAdapter:
    def __init__(self, base_url: str, model: str, api_key: str) -> None:
        if urlsplit(base_url).scheme not in ("http", "https") or not model:
            raise ImageError("A picture server needs an address and a model")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def generate(self, prompt: str, size: str = "1024x1024") -> bytes:
        company_rules.check_model(
            self.model
        )  # Before the picture is asked for: a rule may refuse it.
        text = " ".join(prompt.split())[:MAX_PROMPT]
        if not text or size not in SIZES:
            raise ImageError("A picture needs a prompt and a size it knows")
        payload = {"model": self.model, "prompt": text, "size": size, "n": 1}
        if self.model.startswith("dall-e"):  # Those answer with a link unless asked for the bytes.
            payload["response_format"] = "b64_json"
        answer = _call(
            post_json_now, f"{self.base_url}/images/generations", self._headers(), payload
        )
        return _picture_of(answer)

    def edit(self, source: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        company_rules.check_model(self.model)
        text = " ".join(prompt.split())[:MAX_PROMPT]
        if not text or not source or len(source) > MAX_PICTURE_BYTES or size not in SIZES:
            raise ImageError("An edit needs a picture, a prompt and a size it knows")
        boundary = secrets.token_hex(16)
        fields = {"model": self.model, "prompt": text, "size": size, "n": "1"}
        body = _multipart(boundary, fields, source)
        headers = {
            **self._headers(),
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }
        answer = _call_raw(f"{self.base_url}/images/edits", headers, body)
        return _picture_of(answer)


def _multipart(boundary: str, fields: Dict[str, str], picture: bytes) -> bytes:
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="source.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode()
        + picture
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts)


def _call(send: Any, url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return send(url, headers, payload, timeout=TIMEOUT_S)
    except ProviderError as exc:
        raise ImageError(str(exc)) from exc


def _call_raw(url: str, headers: Dict[str, str], body: bytes) -> Dict[str, Any]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _OPENER.open(request, timeout=TIMEOUT_S) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # A failed call of any kind: nothing is saved, the reason is said.
        raise ImageError(f"The picture server did not answer: {type(exc).__name__}") from exc


def _picture_of(answer: Dict[str, Any]) -> bytes:
    """The picture in a provider's answer. A link is not followed: that would be a second call."""
    try:
        encoded: Optional[str] = answer["data"][0]["b64_json"]
    except (KeyError, IndexError, TypeError):
        raise ImageError("The answer had no picture in it") from None
    try:
        data = base64.b64decode(encoded or "", validate=True)
    except ValueError:
        raise ImageError("The picture in the answer is not valid") from None
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF")):
        raise ImageError("The answer is not a picture")
    return data
