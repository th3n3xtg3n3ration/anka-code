# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Shared asynchronous JSON HTTP helpers for model provider adapters."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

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
        reset_at: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        # Seconds since 1970 when a limit comes back, if the provider says so.
        self.reset_at = reset_at
        self.retryable = retryable


class EmptyReplyError(ProviderError):
    """The model answered with neither text nor a call; asking it differently can help."""

    def __init__(self, message: str, finish_reason: Any = "") -> None:
        super().__init__(message)
        # "length" when a model spent all its room on thinking.
        self.cut_off = str(finish_reason).lower() in {"length", "max_tokens"}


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


def _reset_at(headers: Any) -> Optional[float]:
    """X-RateLimit-Reset tells, in milliseconds since 1970, when a limit comes back."""
    try:
        return float(headers.get("X-RateLimit-Reset")) / 1000
    except (AttributeError, TypeError, ValueError):
        return None


class _KeepHeadersOnTheHost(urllib.request.HTTPRedirectHandler):
    """Keys and custom headers are not sent on after a redirect that leaves the server."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and not _same_server(req.full_url, newurl):
            redirected.headers.clear()
            redirected.unredirected_hdrs.clear()
        return redirected


def _same_server(original: str, target: str) -> bool:
    """The same host, and no step down from https to http."""
    before, after = urlsplit(original), urlsplit(target)
    if before.netloc.lower() != after.netloc.lower():
        return False
    return not (before.scheme.lower() == "https" and after.scheme.lower() != "https")


_OPENER = urllib.request.build_opener(_KeepHeadersOnTheHost)


@contextmanager
def _open(
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict[str, Any]],
    timeout: float,
) -> Iterator[Any]:
    """Send a request and translate every transport failure into ProviderError."""
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            yield response
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        raise ProviderError(
            f"Provider HTTP {exc.code}: {_error_detail(body, str(exc))}",
            status=exc.code,
            retry_after=_retry_after(exc.headers),
            retryable=exc.code in RETRYABLE_STATUS,
            reset_at=_reset_at(exc.headers),
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise ProviderError(f"Provider request timed out after {timeout:.0f}s") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"Provider connection failed: {exc.reason}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError(f"Provider connection failed: {exc}") from exc


def _request_json(
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict[str, Any]],
    timeout: float,
) -> Dict[str, Any]:
    with _open(url, headers, payload, timeout) as response:
        body = response.read().decode("utf-8", errors="replace")
    try:
        result = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ProviderError("Provider returned a non-JSON response") from exc
    if not isinstance(result, dict):
        raise ProviderError("Provider returned an unexpected response shape")
    return result


async def in_daemon_thread(work: Callable[[threading.Event], Any]) -> Any:
    """Run blocking I/O without tying the event loop's shutdown to it.

    The loop joins its own executor on shutdown, so Ctrl+C would hang there
    until the provider answered. ``work`` receives an event that is set when
    nobody waits for its result any more.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()
    abandoned = threading.Event()

    def deliver(result: Any, error: Optional[BaseException]) -> None:
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def run() -> None:
        result: Any = None
        error: Optional[BaseException] = None
        try:
            result = work(abandoned)
        except Exception as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(deliver, result, error)
        except RuntimeError:
            pass  # The loop closed while the request was in flight.

    threading.Thread(target=run, name="anka-provider", daemon=True).start()
    try:
        return await future
    finally:
        abandoned.set()


async def post_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    *,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """POST a JSON payload without blocking the asyncio event loop."""
    return await in_daemon_thread(lambda _abandoned: _request_json(url, headers, payload, timeout))


async def stream_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    on_chunk: Callable[[Dict[str, Any]], None],
    *,
    timeout: float = 60.0,
) -> None:
    """POST a payload and pass on each JSON document of an SSE or NDJSON reply.

    ``on_chunk`` runs on the event loop, in order, and before this returns.
    ``timeout`` limits each read rather than the whole reply.
    """
    loop = asyncio.get_running_loop()
    failures: List[BaseException] = []

    def handle(chunk: Dict[str, Any]) -> None:
        if failures:
            return
        try:
            on_chunk(chunk)
        except Exception as exc:
            failures.append(exc)

    def work(abandoned: threading.Event) -> None:
        with _open(url, headers, payload, timeout) as response:
            for raw in response:
                if abandoned.is_set() or failures:
                    return  # Closing the connection also stops a local model.
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("data:"):
                    line = line[5:].strip()
                if not line.startswith("{"):
                    continue  # Blank lines, "event:" names, keep-alives, [DONE].
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ProviderError("Provider sent a malformed stream") from exc
                try:
                    loop.call_soon_threadsafe(handle, chunk)
                except RuntimeError:
                    return

    await in_daemon_thread(work)
    if failures:
        raise failures[0]


def raise_stream_error(chunk: Dict[str, Any]) -> None:
    """Providers report failures after the 200 status inside the stream."""
    if chunk.get("error"):
        raise ProviderError(f"Provider error: {_error_detail(json.dumps(chunk), 'unknown')}")


async def stream_chat_completion(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    emit: Callable[[str, str], None],
    *,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """Stream an OpenAI-compatible completion; return the non-streaming shape."""
    text: List[str] = []
    calls: Dict[int, Dict[str, Any]] = {}
    finish: Dict[str, Any] = {"reason": None}
    result: Dict[str, Any] = {}

    def on_chunk(chunk: Dict[str, Any]) -> None:
        raise_stream_error(chunk)
        if chunk.get("model"):
            result["model"] = chunk["model"]
        if chunk.get("usage"):
            result["usage"] = chunk["usage"]
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            reasoning = delta.get("reasoning") or delta.get("reasoning_content")
            if isinstance(reasoning, str) and reasoning:
                emit("reasoning", reasoning)
            content = delta.get("content")
            if isinstance(content, str) and content:
                text.append(content)
                emit("text", content)
            for part in delta.get("tool_calls") or []:
                index = part.get("index")
                if index is None:  # Some providers send whole calls without one.
                    index = len(calls) if part.get("id") else max(len(calls) - 1, 0)
                call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                function = part.get("function") or {}
                call["id"] = part.get("id") or call["id"]
                if function.get("name") and not call["name"]:
                    call["name"] = function["name"]
                    emit("tool", call["name"])
                if function.get("arguments"):
                    call["arguments"] += function["arguments"]
                    emit("tool_input", function["arguments"])
            finish["reason"] = choice.get("finish_reason") or finish["reason"]

    streaming = {**payload, "stream": True, "stream_options": {"include_usage": True}}
    await stream_json(url, headers, streaming, on_chunk, timeout=timeout)
    if finish["reason"] is None:
        raise ProviderError("Provider closed the stream before the reply was complete")
    message: Dict[str, Any] = {"content": "".join(text)}
    if calls:
        message["tool_calls"] = [
            {"id": call["id"], "function": call} for _index, call in sorted(calls.items())
        ]
    result["choices"] = [{"message": message, "finish_reason": finish["reason"]}]
    return result


def post_json_now(
    url: str, headers: Dict[str, str], payload: Dict[str, Any], *, timeout: float
) -> Dict[str, Any]:
    """POST a JSON document synchronously; for a caller that has no event loop, such as a console."""
    return _request_json(url, headers, payload, timeout)


def get_json(
    url: str, headers: Optional[Dict[str, str]] = None, *, timeout: float
) -> Dict[str, Any]:
    """GET a JSON document synchronously."""
    return _request_json(url, headers or {}, None, timeout)
