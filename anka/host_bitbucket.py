# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Bitbucket Cloud: pull requests read and reviewed through its 2.0 API, with a bearer token."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from anka import host_rest
from anka.github import GitHubError, PullRequest

NAME = "Bitbucket"
API = "https://api.bitbucket.org/2.0"
MAX_PAGES = 20
STATES = {"OPEN": "OPEN", "MERGED": "MERGED", "DECLINED": "CLOSED", "SUPERSEDED": "CLOSED"}


class BitbucketHost:
    name = "bitbucket"

    def __init__(self, base: str, repository: str, token: str, local_ok: bool = False) -> None:
        if repository.count("/") != 1 or not all(repository.split("/")):
            raise GitHubError("The Bitbucket repository must be workspace/repository")
        self.base = host_rest.secure_base(base, local_ok)
        self.repository = repository
        self.token = token
        # The token is bound to this address when the client is made.
        auth = {"Authorization": f"Bearer {token}"} if token else {}
        self._client = host_rest.Client(NAME, self.base, auth, local_ok)

    @classmethod
    def for_origin(cls, root: Path) -> "BitbucketHost":
        from anka.github import _run
        from anka.host_gitlab import project_path

        url = _run(["git", "remote", "get-url", "origin"], root).strip()
        token = host_rest.token_from_environment("BITBUCKET_TOKEN")
        return cls(API, project_path(url), token)

    def _call(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        return self._client.request(method, f"{self.base}{path}", body)

    def _pr(self, number: int) -> str:
        return f"/repositories/{self.repository}/pullrequests/{int(number)}"

    def read_change(self, root: Path, number: int) -> PullRequest:
        data = self._call("GET", self._pr(number))
        source = data.get("source") or {}
        destination = data.get("destination") or {}
        same = (source.get("repository") or {}).get("full_name") == (
            destination.get("repository") or {}
        ).get("full_name")
        return PullRequest(
            int(data["id"]),
            str(data.get("title") or "").strip(),
            str(((data.get("links") or {}).get("html") or {}).get("href") or ""),
            STATES.get(str(data.get("state")), str(data.get("state", ""))),
            str((destination.get("branch") or {}).get("name") or ""),
            str((source.get("commit") or {}).get("hash") or ""),
            not same,
            f"refs/pull-requests/{int(number)}/from",
        )

    def comments(self, root: Path, number: int) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._call("GET", f"{self._pr(number)}/comments?pagelen=100&page={page}")
            values = (data or {}).get("values") or []
            for value in values:
                author = value.get("user") or {}
                items.append(
                    {
                        "user": {"login": author.get("nickname", "")},
                        "body": (value.get("content") or {}).get("raw", ""),
                    }
                )
            if not values or not (data or {}).get("next"):
                break
        return items

    def post_review(
        self, root: Path, number: int, body: str, comments: Sequence[Dict[str, Any]], commit: str
    ) -> None:
        # Bitbucket has no review that bundles comments: each one is a comment of its own.
        for comment in comments:
            self._call(
                "POST",
                f"{self._pr(number)}/comments",
                {
                    "content": {"raw": str(comment["body"])[:60_000]},
                    "inline": {"path": comment["path"], "to": int(comment["line"])},
                },
            )
        if body:
            self._call("POST", f"{self._pr(number)}/comments", {"content": {"raw": body[:60_000]}})

    def signed_in(self, root: Path) -> str:
        return str(self._call("GET", "/user").get("nickname", ""))
