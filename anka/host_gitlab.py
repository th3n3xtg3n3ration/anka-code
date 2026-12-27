# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""GitLab: merge requests read and reviewed through its REST API, with a token in PRIVATE-TOKEN."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote, urlparse

from anka import host_rest
from anka.github import GitHubError, PullRequest

NAME = "GitLab"
MAX_PAGES = 20


def project_path(url: str) -> str:
    """group/sub/project from an origin address, without .git."""
    if "://" in url:
        path = urlparse(url).path
    else:  # git@host:group/project.git
        path = url.split(":", 1)[-1]
    return path.strip("/").removesuffix(".git")


def _auth(token: str) -> Dict[str, str]:
    return {"PRIVATE-TOKEN": token} if token else {}


class GitLabHost:
    name = "gitlab"

    def __init__(self, base: str, project: str, token: str, local_ok: bool = False) -> None:
        if not project:
            raise GitHubError("The GitLab project path is empty")
        self.base = host_rest.secure_base(base, local_ok)
        self.project = quote(project, safe="")
        self.token = token
        # The token is bound to this address when the client is made.
        self._client = host_rest.Client(NAME, self.base, _auth(token), local_ok)

    @classmethod
    def for_origin(cls, root: Path) -> "GitLabHost":
        from anka.code_host import origin_host
        from anka.github import _run

        host = origin_host(root)
        url = _run(["git", "remote", "get-url", "origin"], root).strip()
        token = host_rest.token_from_environment("GITLAB_TOKEN")
        return cls(f"https://{host}/api/v4", project_path(url), token)

    def _call(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        return self._client.request(method, f"{self.base}{path}", body)

    def _mr(self, number: int) -> str:
        return f"/projects/{self.project}/merge_requests/{int(number)}"

    def read_change(self, root: Path, number: int) -> PullRequest:
        data = self._call("GET", self._mr(number))
        state = {"opened": "OPEN", "merged": "MERGED", "closed": "CLOSED"}.get(
            str(data.get("state")), str(data.get("state", "")).upper()
        )
        return PullRequest(
            int(data["iid"]),
            str(data.get("title") or "").strip(),
            str(data.get("web_url") or ""),
            state,
            str(data.get("target_branch") or ""),
            str(data.get("sha") or (data.get("diff_refs") or {}).get("head_sha") or ""),
            bool(data.get("source_project_id") != data.get("target_project_id")),
            f"refs/merge-requests/{int(number)}/head",
        )

    def comments(self, root: Path, number: int) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            notes = self._call("GET", f"{self._mr(number)}/notes?per_page=100&page={page}")
            if not notes:
                break
            for note in notes:
                author = note.get("author") or {}
                # Shaped like GitHub's comments, so the review reads both the same way.
                items.append(
                    {"user": {"login": author.get("username", "")}, "body": note.get("body", "")}
                )
        return items

    def post_review(
        self, root: Path, number: int, body: str, comments: Sequence[Dict[str, Any]], commit: str
    ) -> None:
        # The diff's commits place each comment; GitLab refuses a place from another commit.
        refs = self._call("GET", self._mr(number)).get("diff_refs") or {}
        for comment in comments:
            self._call(
                "POST",
                f"{self._mr(number)}/discussions",
                {
                    "body": str(comment["body"])[:60_000],
                    "position": {
                        "position_type": "text",
                        "base_sha": refs.get("base_sha", ""),
                        "start_sha": refs.get("start_sha", ""),
                        "head_sha": refs.get("head_sha", commit),
                        "new_path": comment["path"],
                        "new_line": int(comment["line"]),
                    },
                },
            )
        if body:
            self._call("POST", f"{self._mr(number)}/notes", {"body": body[:60_000]})

    def signed_in(self, root: Path) -> str:
        return str(self._call("GET", "/user").get("username", ""))
