# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The JSON calls that Slack and Discord need. Redirects are refused; a token is never in an error text."""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Sequence, Tuple

from anka.cli.chat_outbox import never_connected
from anka.cli.chat_team import ChatError
from anka.cli.language import t

MAX_REPLY = 512 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str):
        return None  # A redirect is a refusal, never a second address.


def opener(local_test: bool) -> urllib.request.OpenerDirector:
    handlers: list = [_NoRedirect()]
    if local_test:
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def call(
    send: urllib.request.OpenerDirector,
    url: str,
    method: str,
    headers: Dict[str, str],
    body: Any = None,
) -> Tuple[int, Any]:
    """(status, decoded JSON or {}). Transport errors say only that the service cannot be reached."""
    if body is None or isinstance(body, bytes):
        data = body  # Forms are sent as they are.
    else:
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        # The URL holds the token in some services: an error text is never shown.
        try:
            with send.open(request, timeout=20) as response:
                status, raw = response.status, response.read(MAX_REPLY)
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read(MAX_REPLY)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise ChatError(
            t("The chat service cannot be reached"), not_sent=never_connected(exc)
        ) from None
    try:
        found = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        found = {}
    return status, found if isinstance(found, (dict, list)) else {}


def multipart(parts: Sequence[Tuple[str, Optional[str], str, bytes]]) -> Tuple[bytes, str]:
    """A form body: each part is (field name, file name or None, content type, bytes)."""
    boundary = os.urandom(12).hex()
    body = b""
    for name, filename, kind, data in parts:
        disposition = f'form-data; name="{name}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        body += f"--{boundary}\r\nContent-Disposition: {disposition}\r\nContent-Type: {kind}\r\n\r\n".encode()
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def call_raw(
    send: urllib.request.OpenerDirector,
    url: str,
    method: str,
    headers: Dict[str, str],
    data: bytes,
) -> int:
    """Sends bytes and gives back the status only: the answer of an upload is not needed."""
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        try:
            with send.open(request, timeout=60) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise ChatError(
            t("The chat service cannot be reached"), not_sent=never_connected(exc)
        ) from None
