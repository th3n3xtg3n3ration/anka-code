# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signing in to OpenRouter in the browser, so that no key is typed.

OpenRouter offers this sign-in to other programs (PKCE with S256): the browser opens its own
page, the user signs in there, and OpenRouter sends a one-time code back to this computer.
The code is then exchanged for an API key at OpenRouter, and the key goes into the key store.
Nothing is sent to any other address, and the key never goes into an address or a log.
https://openrouter.ai/docs/guides/overview/auth/oauth
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import urllib.request
from typing import Any, Callable, Dict
from urllib.parse import parse_qs, urlencode, urlsplit

from anka.agent.mcp_oauth import OAuthError, _Callback, _open

AUTH_URL = "https://openrouter.ai/auth"
EXCHANGE_URL = "https://openrouter.ai/api/v1/auth/keys"
PROVIDER = "openrouter"
# The sign-in service's own host: the code and the key only ever go there.
OWN_HOST = "openrouter.ai"
MAX_KEY_CHARACTERS = 512


def _own(url: str) -> str:
    """Refuse any address that is not the provider's own, https, without a login in it."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != OWN_HOST or parts.username or parts.password:
        raise OAuthError("the address of the sign-in is not OpenRouter's own")
    return url


def new_attempt() -> Dict[str, str]:
    """A fresh verifier, its S256 challenge, and a state that names this one sign-in."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return {
        "verifier": verifier,
        "challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"),
        "state": secrets.token_urlsafe(24),
    }


def authorization_address(callback: str, challenge: str) -> str:
    """The page the browser opens; the callback is a localhost address of this run."""
    query = {
        "callback_url": callback,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{_own(AUTH_URL)}?{urlencode(query)}"


def code_from(answer: str) -> str:
    """The code OpenRouter sent back. The path it came to already named this run's state."""
    given = parse_qs(answer, keep_blank_values=True)
    if "error" in given:
        raise OAuthError("the sign-in was refused")
    codes = given.get("code") or []
    if len(codes) != 1 or not codes[0] or len(codes[0]) > MAX_KEY_CHARACTERS:
        raise OAuthError("the answer to the sign-in is not valid")
    return codes[0]


def exchange(code: str, verifier: str) -> str:
    """Trade the one-time code for the API key; no redirect is followed."""
    body = json.dumps(
        {"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}
    ).encode("utf-8")
    request = urllib.request.Request(
        _own(EXCHANGE_URL),
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Anka",
        },
        method="POST",
    )
    status, _headers, raw = _open(request)
    try:
        answer: Any = json.loads(raw)
    except ValueError:
        answer = None
    key = answer.get("key") if isinstance(answer, dict) else None
    if status != 200 or not isinstance(key, str) or not _key_ok(key):
        # Only the code of a refusal is named: its text could repeat something secret.
        code_name = answer.get("error") if isinstance(answer, dict) else None
        named = isinstance(code_name, str) and re.fullmatch(r"\w{1,60}", code_name)
        reason = f": {code_name}" if named else ""
        raise OAuthError(f"OpenRouter did not give a key (HTTP {status}){reason}")
    return key


def _key_ok(key: str) -> bool:
    return 0 < len(key) <= MAX_KEY_CHARACTERS and all(c.isalnum() or c in "-_." for c in key)


def sign_in(
    show: Callable[[str], None],
    page: str,
    store: Callable[[str], None],
    port: int = 0,
) -> None:
    """Sign in with the browser and hand the key to ``store``.

    ``show`` gets the address to open; ``page`` is what the browser shows after the answer.
    Only one answer is taken, and only on the path that carries this run's state.
    """
    attempt = new_attempt()
    try:
        callback = _Callback(page, port, path=f"/callback/{attempt['state']}")
    except OSError as exc:
        raise OAuthError(f"port {port} is in use; try again") from exc
    threading.Thread(target=callback.serve_forever, daemon=True).start()
    try:
        # "localhost" is what OpenRouter allows for a program on this computer.
        callback_url = f"http://localhost:{callback.server_port}/callback/{attempt['state']}"
        show(authorization_address(callback_url, attempt["challenge"]))
        answer = callback.wait()
    finally:
        callback.shutdown()
        callback.server_close()
    key = exchange(code_from(answer), attempt["verifier"])
    store(key)


def key_store(manager: Any) -> Callable[[str], None]:
    """Put the key where the saved keys are kept; it is never printed."""

    def store(key: str) -> None:
        manager.set_key(PROVIDER, key)

    return store


__all__ = ["sign_in", "exchange", "authorization_address", "new_attempt", "code_from", "key_store"]
