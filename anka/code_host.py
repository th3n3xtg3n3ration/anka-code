# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One interface for the code hosting sites a review reads and writes to.

GitHub is the first host, and it keeps its behaviour: it still goes through the GitHub CLI. Each
other host is a small REST client with the same four methods. The host comes from the address of
the project's `origin` remote; a host that is not recognised is GitHub, as before. A token is sent
only to the host it belongs to, and a redirect to any other address is refused.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence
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


def normalise(host: str) -> str:
    """A host name as compared: lower case, no trailing dot, no port."""
    return host.strip().lower().rstrip(".")


def origin_host(root: Path) -> str:
    """The host name of the origin remote, normalised; empty when there is no remote.

    The name is the one the address really goes to: a user part (https://gitlab.com@evil.example/)
    is not the host, and neither is a port.
    """
    try:
        url = _run(["git", "remote", "get-url", "origin"], root).strip()
    except GitHubError:
        return ""
    if "://" not in url:  # git@host:path, the scp-like form; the host follows the last "@"
        host = url.rsplit("@", 1)[-1].split(":", 1)[0]
    else:
        host = urlparse(url).hostname or ""
    return normalise(host)


# The hosts Anka knows by exact name; a name that only ends with one of them is someone else's.
KNOWN = {
    "gitlab.com": "gitlab",
    "bitbucket.org": "bitbucket",
    "dev.azure.com": "azure",
    "ssh.dev.azure.com": "azure",
}
VISUAL_STUDIO = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.visualstudio\.com")


def own_gitlab_host() -> str:
    """The one GitLab of its own that the user named, in GITLAB_HOST; never a project's file."""
    return normalise(os.environ.get("GITLAB_HOST", ""))


def provider_of(host: str) -> Optional[str]:
    """The provider of a normalised host name, by exact match; None when it is not one of ours."""
    if host in KNOWN:
        return KNOWN[host]
    if VISUAL_STUDIO.fullmatch(host):
        return "azure"
    if host and host == own_gitlab_host():
        return "gitlab"
    return None


def for_root(root: Path) -> CodeHost:
    """The host of this project. An unknown host is GitHub, as it always was, unless it looks like
    GitLab: then nothing is sent, and the user is told how to allow it."""
    from anka import host_azure, host_bitbucket, host_gitlab  # They import this module.

    host = origin_host(root)
    kind = provider_of(host)
    if kind == "gitlab":
        return host_gitlab.GitLabHost.for_origin(root)
    if kind == "bitbucket":
        return host_bitbucket.BitbucketHost.for_origin(root)
    if kind == "azure":
        return host_azure.AzureHost.for_origin(root)
    if "gitlab" in host:
        raise GitHubError(
            f"{host} looks like a GitLab that Anka does not know, so nothing was sent to it. "
            f"To allow it, set GITLAB_HOST={host} in your environment."
        )
    return GitHubHost()
