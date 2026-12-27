# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A project never chooses where a token goes: only the hosts Anka knows, or the one GitLab the
user named in GITLAB_HOST, get a token, and nothing is sent to a look-alike."""

import subprocess

import pytest

from anka import code_host, host_gitlab, host_rest
from anka.github import GitHubError


@pytest.fixture
def no_requests(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a request was made")

    monkeypatch.setattr(host_rest, "call", refuse)
    monkeypatch.setenv("GITLAB_TOKEN", "secret-token")
    monkeypatch.delenv("GITLAB_HOST", raising=False)


def repo(path, url):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True)
    return path


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.evil.example/group/repo.git",
        "https://gitlab.com.evil.example/group/repo.git",
        "https://gitlab.company.test.attacker/group/repo.git",
        "git@gitlab.evil.example:group/repo.git",
    ],
)
def test_a_look_alike_gitlab_gets_no_request_and_no_token(tmp_path, no_requests, url):
    with pytest.raises(GitHubError, match="GITLAB_HOST"):
        code_host.for_root(repo(tmp_path, url))


def test_a_user_part_cannot_make_an_address_look_like_gitlab_com(tmp_path, no_requests):
    host = code_host.for_root(repo(tmp_path, "https://gitlab.com@evil.example/group/repo.git"))
    assert not isinstance(host, host_gitlab.GitLabHost)
    assert isinstance(host, code_host.GitHubHost)


def test_upper_case_and_a_trailing_dot_name_the_same_gitlab(tmp_path, no_requests):
    host = code_host.for_root(repo(tmp_path, "https://GitLab.COM./group/repo.git"))
    assert isinstance(host, host_gitlab.GitLabHost)
    assert host.base == "https://gitlab.com/api/v4"


def test_the_gitlab_the_user_named_is_allowed_and_only_that_one(tmp_path, monkeypatch, no_requests):
    monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.test")
    host = code_host.for_root(repo(tmp_path / "ok", "https://gitlab.corp.test/group/repo.git"))
    assert (
        isinstance(host, host_gitlab.GitLabHost) and host.base == "https://gitlab.corp.test/api/v4"
    )
    with pytest.raises(GitHubError):
        code_host.for_root(repo(tmp_path / "other", "https://gitlab.other.test/group/repo.git"))


def test_the_bound_client_refuses_an_address_on_another_host(monkeypatch):
    sent = []
    monkeypatch.setattr(host_rest, "call", lambda *a, **k: sent.append(a))
    client = host_rest.Client("GitLab", "https://gitlab.com/api/v4", {"PRIVATE-TOKEN": "t"})
    with pytest.raises(GitHubError, match="not the host this client is bound to"):
        client.request("GET", "https://gitlab.evil.example/api/v4/user")
    assert sent == []


def test_a_base_with_a_user_part_is_refused():
    with pytest.raises(GitHubError, match="user name"):
        host_rest.secure_base("https://gitlab.com@evil.example/api/v4")
