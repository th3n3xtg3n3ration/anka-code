# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Azure DevOps Repos: pull requests read and reviewed through its REST API, with a PAT."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import unquote, urlparse

from anka import host_rest
from anka.github import GitHubError, PullRequest

NAME = "Azure DevOps"
API_VERSION = "api-version=7.0"
STATES = {"active": "OPEN", "completed": "MERGED", "abandoned": "CLOSED"}


def locate(url: str):
    """(organization, project, repository) from an origin address such as
    https://dev.azure.com/org/project/_git/repo or git@ssh.dev.azure.com:v3/org/project/repo."""
    if "://" in url:
        segments = [unquote(part) for part in urlparse(url).path.split("/") if part]
    else:
        segments = [unquote(part) for part in url.split(":", 1)[-1].split("/") if part]
    if "_git" in segments:
        index = segments.index("_git")
        before = segments[:index]
        if len(before) >= 2:
            return before[-2], before[-1], segments[index + 1] if index + 1 < len(segments) else ""
    if segments and segments[0] == "v3" and len(segments) >= 4:
        return segments[1], segments[2], segments[3]
    raise GitHubError("This Azure DevOps address is not a Git repository address")


class AzureHost:
    name = "azure"

    def __init__(
        self, base: str, organization_base: str, token: str, local_ok: bool = False
    ) -> None:
        self.base = host_rest.secure_base(base, local_ok)
        self.organization_base = host_rest.secure_base(organization_base, local_ok)
        self.token = token
        # Each token is bound to its address when the client is made: the repository's and the
        # organization's, both on dev.azure.com.
        auth = (
            {
                "Authorization": "Basic "
                + base64.b64encode(f":{token}".encode("utf-8")).decode("ascii")
            }
            if token
            else {}
        )
        self._client = host_rest.Client(NAME, self.base, auth, local_ok)
        self._org = host_rest.Client(NAME, self.organization_base, auth, local_ok)

    @classmethod
    def for_origin(cls, root: Path) -> "AzureHost":
        from anka.github import _run

        url = _run(["git", "remote", "get-url", "origin"], root).strip()
        organization, project, repository = locate(url)
        token = host_rest.token_from_environment("AZURE_DEVOPS_TOKEN")
        org = f"https://dev.azure.com/{organization}"
        return cls(f"{org}/{project}/_apis/git/repositories/{repository}", org, token)

    def _call(self, method: str, url: str, body: Optional[Any] = None) -> Any:
        return self._client.request(method, url, body)

    def _pr(self, number: int) -> str:
        return f"{self.base}/pullrequests/{int(number)}?{API_VERSION}"

    def read_change(self, root: Path, number: int) -> PullRequest:
        data = self._call("GET", self._pr(number))
        branch = lambda ref: str(ref or "").removeprefix("refs/heads/")  # noqa: E731
        return PullRequest(
            int(data["pullRequestId"]),
            str(data.get("title") or "").strip(),
            f"{self.base}/pullrequest/{int(number)}",
            STATES.get(str(data.get("status")), str(data.get("status", "")).upper()),
            branch(data.get("targetRefName")),
            str((data.get("lastMergeSourceCommit") or {}).get("commitId") or ""),
            bool(data.get("forkSource")),
            str(data.get("sourceRefName") or ""),
        )

    def comments(self, root: Path, number: int) -> List[Dict[str, Any]]:
        threads = self._call("GET", f"{self.base}/pullrequests/{int(number)}/threads?{API_VERSION}")
        items: List[Dict[str, Any]] = []
        for thread in (threads or {}).get("value") or []:
            for comment in thread.get("comments") or []:
                author = comment.get("author") or {}
                items.append(
                    {
                        "user": {"login": author.get("uniqueName", "")},
                        "body": comment.get("content", ""),
                    }
                )
        return items

    def post_review(
        self, root: Path, number: int, body: str, comments: Sequence[Dict[str, Any]], commit: str
    ) -> None:
        url = f"{self.base}/pullrequests/{int(number)}/threads?{API_VERSION}"
        for comment in comments:
            line = int(comment["line"])
            self._call(
                "POST",
                url,
                {
                    "comments": [
                        {
                            "parentCommentId": 0,
                            "content": str(comment["body"])[:60_000],
                            "commentType": 1,
                        }
                    ],
                    "status": 1,
                    "threadContext": {
                        "filePath": "/" + str(comment["path"]).lstrip("/"),
                        "rightFileStart": {"line": line, "offset": 1},
                        "rightFileEnd": {"line": line, "offset": 1},
                    },
                },
            )
        if body:
            self._call(
                "POST",
                url,
                {
                    "comments": [
                        {"parentCommentId": 0, "content": body[:60_000], "commentType": 1}
                    ],
                    "status": 1,
                },
            )

    def signed_in(self, root: Path) -> str:
        data = self._org.request(
            "GET", f"{self.organization_base}/_apis/connectionData?{API_VERSION}"
        )
        return str(((data or {}).get("authenticatedUser") or {}).get("uniqueName", ""))
