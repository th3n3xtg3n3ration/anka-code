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
    """The base address, which must be https; plain http only for a loopback test server."""
    parts = urlparse(base)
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
