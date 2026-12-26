# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the screen and its live files may show: no keys, no secrets, no control characters."""

from __future__ import annotations

import re
from typing import Iterable

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# Files whose contents are never shown: config, credentials and key material.
SENSITIVE_NAME_PATTERNS = [
    re.compile(r"^\.?anka\.yaml$"),
    re.compile(r"^credentials", re.IGNORECASE),
    re.compile(r"^\.env(\..*)?$"),
    re.compile(r"\.(pem|key|p12|pfx)$", re.IGNORECASE),
    re.compile(r"^id_(rsa|ed25519|ecdsa)"),
]

# Anything that looks like a provider key or a key/value secret pair.
REDACT_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(
        r"(?i)((?:api[_-]?key|secret|password|token|credential)[A-Za-z_]*[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"
    ),
]


def redact(text: str) -> str:
    """Mask provider keys and key/value secrets in text shown on the screen."""
    out = text
    for pattern in REDACT_PATTERNS:
        if pattern.groups:
            out = pattern.sub(lambda m: m.group(1) + "[redacted]", out)
        else:
            out = pattern.sub("[redacted]", out)
    return out


def hide_known(text: str, secrets: Iterable[str]) -> str:
    """Replace the values of known keys, longest first, then redact what is left."""
    out = text
    for secret in secrets:
        if secret:
            out = out.replace(secret, "[hidden]")
    return redact(out)


def clean_text(text: str, limit: int) -> str:
    """Printable text of at most ``limit`` characters, without control characters."""
    return CONTROL_CHARS.sub("", text)[:limit]


def is_sensitive_name(name: str) -> bool:
    return any(pattern.search(name) for pattern in SENSITIVE_NAME_PATTERNS)
