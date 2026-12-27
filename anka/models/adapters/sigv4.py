# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""AWS Signature Version 4 with the standard library only, so that Bedrock needs no new package."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from typing import Dict, Optional
from urllib.parse import parse_qsl, quote, urlsplit


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def _query(url: str) -> str:
    pairs = sorted(
        (quote(k, safe="-_.~"), quote(v, safe="-_.~"))
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    )
    return "&".join(f"{k}={v}" for k, v in pairs)


def _path(url: str) -> str:
    # Each path segment is encoded once more, as AWS does for every service but S3.
    path = urlsplit(url).path or "/"
    return quote(path, safe="/-_.~")


def sign(
    method: str,
    url: str,
    body: bytes,
    headers: Dict[str, str],
    *,
    region: str,
    service: str,
    access_key: str,
    secret_key: str,
    session_token: str = "",
    when: Optional[dt.datetime] = None,
) -> Dict[str, str]:
    """Return the headers to send: the given ones plus host, x-amz-date, the token and Authorization."""
    now = (when or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    host = urlsplit(url).netloc
    signed = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    signed["host"] = host
    signed["x-amz-date"] = stamp
    if session_token:
        signed["x-amz-security-token"] = session_token
    names = sorted(signed)
    canonical = "\n".join(
        [
            method.upper(),
            _path(url),
            _query(url),
            "".join(f"{name}:{signed[name]}\n" for name in names),
            ";".join(names),
            _sha256(body),
        ]
    )
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, _sha256(canonical.encode("utf-8"))])
    key = _hmac(
        _hmac(_hmac(_hmac(("AWS4" + secret_key).encode("utf-8"), day), region), service),
        "aws4_request",
    )
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    result = dict(headers)
    result.update({k: v for k, v in signed.items() if k not in {name.lower() for name in headers}})
    result["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={';'.join(names)}, Signature={signature}"
    )
    return result
