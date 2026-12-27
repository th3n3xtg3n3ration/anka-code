# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The one HTTP client the code hosts share: a token goes only to its own host, never on a redirect.

It uses only the standard library. A redirect is an error, not a second request: the token would
otherwise follow the redirect to wherever it points.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from anka.github import GitHubError

MAX_RESPONSE_BYTES = 5_000_000
TIMEOUT_SECONDS = 60.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GitHubError(f"The host answered with a redirect ({code}); it was not followed")


_OPENER = urllib.request.build_opener(_NoRedirect)


def secure_base(base: str, local_ok: bool = False) -> str:
    """The base address, which must be https; plain http only for a loopback test server.

    A user part in the address (https://gitlab.com@evil.example/) is refused: the host that a
    request really goes to must be the one the name shows.
    """
    parts = urlparse(base)
    if parts.username is not None or parts.password is not None:
        raise GitHubError("A code host address must not carry a user name")
    if parts.scheme == "https" and parts.hostname:
        return base.rstrip("/")
    if local_ok and parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return base.rstrip("/")
    raise GitHubError("A code host address must use https")


def token_from_environment(*names: str) -> str:
    """The first of the environment variables that is set; the key store is not read here."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def call(
    name: str,
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[Any] = None,
) -> Any:
    """One request; the answer is JSON, or None when it is empty. Errors say what they were."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with _OPENER.open(request, timeout=TIMEOUT_SECONDS) as answer:
            raw = answer.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        problem = exc.read(2000).decode("utf-8", errors="replace").strip()
        raise GitHubError(f"{name} answered {exc.code}: {problem[:400]}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise GitHubError(f"{name} could not be reached: {exc.__class__.__name__}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise GitHubError(f"{name} sent more than the limit")
    return json.loads(raw.decode("utf-8")) if raw.strip() else None


class Client:
    """A client bound to one host when it is made: its token goes to that host and nowhere else.

    Every request is checked again against the bound address, so a caller that builds a URL from
    data it does not control (a remote's name, a link in a reply) cannot send the token elsewhere.
    """

    def __init__(
        self, name: str, base: str, headers: Dict[str, str], local_ok: bool = False
    ) -> None:
        self.name = name
        self.base = secure_base(base, local_ok)
        self.netloc = urlparse(self.base).netloc.lower()
        self._headers = dict(headers)

    def request(self, method: str, url: str, body: Optional[Any] = None) -> Any:
        parts = urlparse(url)
        if parts.netloc.lower() != self.netloc or parts.scheme != urlparse(self.base).scheme:
            raise GitHubError(f"{self.name}: the address is not the host this client is bound to")
        return call(self.name, method, url, self._headers, body)
