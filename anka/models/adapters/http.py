"""Shared asynchronous JSON HTTP helpers for model provider adapters."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


class ProviderError(RuntimeError):
    """A failed provider request, with what the gateway needs to react to it."""

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int] = None,
        retry_after: Optional[float] = None,
        retryable: bool = True,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.retryable = retryable


def _error_detail(body: str, fallback: str) -> str:
    """Extract the human-readable message most providers nest under "error"."""
    try:
        error = json.loads(body).get("error")
        message = error.get("message") if isinstance(error, dict) else error
    except (ValueError, AttributeError):
        message = None
    return str(message or body or fallback).strip()[:500]


def _retry_after(headers: Any) -> Optional[float]:
    try:
        return max(0.0, float(headers.get("Retry-After")))
    except (AttributeError, TypeError, ValueError):
        return None


def _request_json(
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict[str, Any]],
    timeout: float,
) -> Dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        raise ProviderError(
            f"Provider HTTP {exc.code}: {_error_detail(body, str(exc))}",
            status=exc.code,
            retry_after=_retry_after(exc.headers),
            retryable=exc.code in RETRYABLE_STATUS,
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise ProviderError(f"Provider request timed out after {timeout:.0f}s") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"Provider connection failed: {exc.reason}") from exc
    except OSError as exc:
        raise ProviderError(f"Provider connection failed: {exc}") from exc

    try:
        result = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ProviderError("Provider returned a non-JSON response") from exc
    if not isinstance(result, dict):
        raise ProviderError("Provider returned an unexpected response shape")
    return result


async def post_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    *,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """POST a JSON payload without blocking the asyncio event loop.

    A daemon thread is used instead of the loop's executor because the loop
    joins its executor on shutdown: Ctrl+C would otherwise hang until the
    provider answered.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Dict[str, Any]] = loop.create_future()

    def deliver(result: Optional[Dict[str, Any]], error: Optional[BaseException]) -> None:
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result or {})

    def work() -> None:
        result: Optional[Dict[str, Any]] = None
        error: Optional[BaseException] = None
        try:
            result = _request_json(url, headers, payload, timeout)
        except Exception as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(deliver, result, error)
        except RuntimeError:
            pass  # The loop closed while the request was in flight.

    threading.Thread(target=work, name="anka-provider", daemon=True).start()
    return await future


def get_json(url: str, *, timeout: float) -> Dict[str, Any]:
    """GET a JSON document synchronously."""
    return _request_json(url, {}, None, timeout)
