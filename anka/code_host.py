# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One interface for the code hosting sites a review reads and writes to.

GitHub is the first host, and it keeps its behaviour: it still goes through the GitHub CLI. Each
other host is a small REST client with the same four methods. The host comes from the address of
the project's `origin` remote; a host that is not recognised is GitHub, as before. A token is sent
only to the host it belongs to, and a redirect to any other address is refused.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Protocol, Sequence
from urllib.parse import urlparse

from anka import github
from anka.github import GitHubError, PullRequest, _run


class CodeHost(Protocol):
    name: str

    def read_change(self, root: Path, number: int) -> PullRequest: ...

    def comments(self, root: Path, number: int) -> List[Dict[str, Any]]: ...

    def post_review(
        self, root: Path, number: int, body: str, comments: Sequence[Dict[str, Any]], commit: str
    ) -> None: ...

    def signed_in(self, root: Path) -> str: ...


class GitHubHost:
    """The GitHub CLI, exactly as before the interface existed."""

    name = "github"

    def read_change(self, root: Path, number: int) -> PullRequest:
        return github.read_pull_request(root, number)

    def comments(self, root: Path, number: int) -> List[Dict[str, Any]]:
        return github.pull_request_items(root, number)

    def post_review(
        self, root: Path, number: int, body: str, comments: Sequence[Dict[str, Any]], commit: str
    ) -> None:
        github.post_review(root, number, body, comments, commit)

    def signed_in(self, root: Path) -> str:
        return github.signed_in_login(root)


def origin_host(root: Path) -> str:
    """The host name of the origin remote, lower case; empty when there is no remote."""
    try:
        url = _run(["git", "remote", "get-url", "origin"], root).strip()
    except GitHubError:
        return ""
    if "://" not in url:  # git@host:path, the scp-like form
        host = url.split("@", 1)[-1].split(":", 1)[0]
    else:
        host = urlparse(url).hostname or ""
    return host.lower()


def for_root(root: Path) -> CodeHost:
    """The host of this project. Unknown hosts are GitHub, as they always were."""
    from anka import host_azure, host_bitbucket, host_gitlab  # Imported here: they import this one.

    host = origin_host(root)
    if host == "gitlab.com" or host.startswith("gitlab."):
        return host_gitlab.GitLabHost.for_origin(root)
    if host == "bitbucket.org":
        return host_bitbucket.BitbucketHost.for_origin(root)
    if host.endswith("dev.azure.com") or host.endswith(".visualstudio.com"):
        return host_azure.AzureHost.for_origin(root)
    return GitHubHost()
