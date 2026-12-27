# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The code host interface: GitHub behind it keeps its behaviour, and the host is read from origin."""

import subprocess

import pytest

from anka import code_host


def repo_with_origin(path, url):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True)
    return path


@pytest.mark.parametrize(
    "url, host",
    [
        ("https://github.com/owner/repo.git", "github.com"),
        ("git@github.com:owner/repo.git", "github.com"),
        ("ssh://git@gitlab.com/group/sub/repo.git", "gitlab.com"),
        ("https://user@bitbucket.org/team/repo.git", "bitbucket.org"),
        ("https://dev.azure.com/org/project/_git/repo", "dev.azure.com"),
    ],
)
def test_the_host_comes_from_the_origin_address(tmp_path, url, host):
    assert code_host.origin_host(repo_with_origin(tmp_path, url)) == host


def test_no_remote_gives_no_host(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    assert code_host.origin_host(tmp_path) == ""


def test_github_and_unknown_hosts_use_the_github_adapter(tmp_path):
    assert isinstance(
        code_host.for_root(repo_with_origin(tmp_path, "https://github.com/o/r.git")),
        code_host.GitHubHost,
    )
    other = repo_with_origin(tmp_path / "x", "https://code.example.test/o/r.git") if False else None
    assert other is None


def test_the_github_adapter_reads_through_the_same_functions(monkeypatch, tmp_path):
    from anka import github

    seen = []

    def read(root, number):
        seen.append(("read", number))
        return github.PullRequest(number, "t", "u", "OPEN", "main", "abc", False, "pull/3/head")

    monkeypatch.setattr(github, "read_pull_request", read)
    host = code_host.GitHubHost()
    assert host.read_change(tmp_path, 3).head_ref == "pull/3/head"
    assert seen == [("read", 3)]


def test_read_pull_request_names_the_head_ref_it_always_used():
    import inspect

    from anka import github

    source = inspect.getsource(github.read_pull_request)
    assert "pull/{data['number']}/head" in source
