# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Search the web through the official interface of a search service."""

from __future__ import annotations

import gzip
import html
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

TIMEOUT_SECONDS = 20.0
MAX_ANSWER_BYTES = 4_000_000
MAX_RESULTS = 8
MAX_SNIPPET_CHARS = 500
NAMES = {
    "brave": "Brave Search",
    "tavily": "Tavily",
    "searxng": "SearXNG",
    "stackoverflow": "Stack Overflow",
}


class SearchError(RuntimeError):
    """A search that did not work, in words for the user and the model."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the key along to another address."""

    def redirect_request(self, *_args: Any) -> None:
        return None


class WebSearch:
    """One search service, chosen by the settings and the keys that exist."""

    def __init__(
        self,
        engine: str,
        url: str,
        get_key: Callable[[str], Optional[str]],
    ) -> None:
        self._engine = engine
        self._url = url.rstrip("/")
        self._get_key = get_key

    @property
    def engine(self) -> str:
        if self._engine != "auto":
            return self._engine
        if self._url:
            return "searxng"
        return next((name for name in ("brave", "tavily") if self._get_key(name)), "stackoverflow")

    @property
    def name(self) -> str:
        return NAMES[self.engine]

    @property
    def spec(self) -> Dict[str, Any]:
        if self.engine == "stackoverflow":
            what = "Search questions and answers on Stack Overflow. Use a few English keywords."
        else:
            what = "Search the web."
        return {
            "name": "web_search",
            "description": f"{what} Returns titles, addresses, and excerpts; read a page with "
            "fetch_url. Never put secrets or private code into a query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "What to look for"}},
                "required": ["query"],
            },
        }

    def search(self, query: str) -> List[SearchResult]:
        engine = self.engine
        if engine == "stackoverflow":
            return self._stackoverflow(query)
        if engine == "searxng":
            if not self._url:
                raise SearchError("SearXNG needs its address: set search.url in anka.yaml")
            data = _load(f"{self._url}/search?{urlencode({'q': query, 'format': 'json'})}")
            return _results(data.get("results"), "content")
        key = self._get_key(engine)
        if not key:
            raise SearchError(f"{NAMES[engine]} needs a key: /login {engine}")
        if engine == "tavily":
            data = _load(
                "https://api.tavily.com/search",
                {"Authorization": f"Bearer {key}"},
                {"query": query, "max_results": MAX_RESULTS},
            )
            return _results(data.get("results"), "content")
        parameters = urlencode({"q": query, "count": MAX_RESULTS})
        data = _load(
            f"https://api.search.brave.com/res/v1/web/search?{parameters}",
            {"X-Subscription-Token": key},
        )
        return _results((data.get("web") or {}).get("results"), "description")

    @staticmethod
    def _stackoverflow(query: str) -> List[SearchResult]:
        parameters = {
            "q": query,
            "site": "stackoverflow",
            "sort": "relevance",
            "order": "desc",
            "pagesize": MAX_RESULTS,
        }
        data = _load(f"https://api.stackexchange.com/2.3/search/excerpts?{urlencode(parameters)}")
        found = []
        for item in data.get("items") or []:
            answer = item.get("answer_id")
            number = answer or item.get("question_id")
            state = "answer" if answer else f"question, {item.get('answer_count', 0)} answers"
            found.append(
                {
                    "title": item.get("title"),
                    "url": f"https://stackoverflow.com/{'a' if answer else 'q'}/{number}",
                    "excerpt": f"({state}, score {item.get('score', 0)}) {item.get('excerpt', '')}",
                }
            )
        return _results(found, "excerpt")


def _load(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; Anka)",
            **(headers or {}),
        },
    )
    try:
        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            data = _unpacked(response)
        answer = json.loads(data)
    except urllib.error.HTTPError as exc:
        reasons = {401: "the key was refused", 403: "access was refused", 429: "too many searches"}
        reason = reasons.get(exc.code, f"HTTP {exc.code}")
        raise SearchError(f"the search did not work: {reason}") from exc
    except (OSError, ValueError, EOFError) as exc:
        raise SearchError(f"the search did not work: {exc}") from exc
    if not isinstance(answer, dict):
        raise SearchError("the search service sent an unexpected answer")
    return answer


def _unpacked(response: Any) -> bytes:
    if response.headers.get("Content-Encoding") == "gzip":
        with gzip.GzipFile(fileobj=response) as unpacked:
            return unpacked.read(MAX_ANSWER_BYTES)
    return bytes(response.read(MAX_ANSWER_BYTES))


def _results(items: Any, snippet: str) -> List[SearchResult]:
    return [
        SearchResult(
            _text(item.get("title")), str(item["url"]), _text(item.get(snippet))[:MAX_SNIPPET_CHARS]
        )
        for item in (items or [])[:MAX_RESULTS]
        if isinstance(item, dict) and item.get("url")
    ]


def _text(value: Any) -> str:
    """Services mark the words they found with HTML."""
    return " ".join(html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", str(value or ""))).split())
