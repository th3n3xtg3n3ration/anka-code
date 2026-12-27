# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Bitbucket pull requests: read, comment, post a review; against a strict stand-in server only."""

import pytest

from anka import host_bitbucket
from anka.github import GitHubError
from tests.unit.standin_hosts import Stand

TOKEN = "stand-in-token"
PR = "/2.0/repositories/team/repo/pullrequests/7"
PULL = {
    "id": 7,
    "title": "Add the tally",
    "state": "OPEN",
    "links": {"html": {"href": "https://bitbucket.org/team/repo/pull-requests/7"}},
    "source": {
        "commit": {"hash": "c" * 40},
        "branch": {"name": "tally"},
        "repository": {"full_name": "team/repo"},
    },
    "destination": {"branch": {"name": "main"}, "repository": {"full_name": "team/repo"}},
}


def host_for(stand, token=TOKEN):
    return host_bitbucket.BitbucketHost(f"{stand.base}/2.0", "team/repo", token, local_ok=True)


def routes(extra=None):
    base = {
        ("GET", PR): (200, PULL, {}),
        ("GET", "/2.0/user"): (200, {"nickname": "reviewer"}, {}),
    }
    base.update(extra or {})
    return base


def test_a_pull_request_is_read_with_its_branches_and_head():
    with Stand(routes(), "Authorization", f"Bearer {TOKEN}") as stand:
        change = host_for(stand).read_change(None, 7)
    assert (change.number, change.title, change.state) == (7, "Add the tally", "OPEN")
    assert change.base == "main" and change.head_sha == "c" * 40
    assert change.head_ref == "refs/pull-requests/7/from" and not change.cross_repository


def test_a_fork_is_marked_as_cross_repository():
    fork = {**PULL, "source": {**PULL["source"], "repository": {"full_name": "someone/fork"}}}
    with Stand(routes({("GET", PR): (200, fork, {})}), "Authorization", f"Bearer {TOKEN}") as stand:
        assert host_for(stand).read_change(None, 7).cross_repository


def test_comments_are_read_and_shaped_like_github():
    page = {"values": [{"user": {"nickname": "reviewer"}, "content": {"raw": "anka-finding:f1"}}]}
    with Stand(
        routes({("GET", PR + "/comments"): (200, page, {})}), "Authorization", f"Bearer {TOKEN}"
    ) as stand:
        items = host_for(stand).comments(None, 7)
    assert items == [{"user": {"login": "reviewer"}, "body": "anka-finding:f1"}]


def test_each_comment_is_posted_inline_and_the_summary_last():
    posted = []

    def comment(record):
        posted.append(record["body"])
        return 201, {}, {}

    extra = {("POST", PR + "/comments"): comment}
    finding = {"path": "calc.py", "line": 2, "body": "**important**: wrong"}
    with Stand(routes(extra), "Authorization", f"Bearer {TOKEN}") as stand:
        host_for(stand).post_review(None, 7, "Summary", [finding], "c" * 40)
    assert posted[0] == {
        "content": {"raw": "**important**: wrong"},
        "inline": {"path": "calc.py", "to": 2},
    }
    assert posted[1] == {"content": {"raw": "Summary"}}


def test_a_wrong_token_is_refused():
    with Stand(routes(), "Authorization", f"Bearer {TOKEN}") as stand:
        with pytest.raises(GitHubError, match="answered 401"):
            host_for(stand, token="nope").read_change(None, 7)


def test_a_redirect_is_not_followed():
    with Stand({}, "Authorization", f"Bearer {TOKEN}") as elsewhere:
        target = {("GET", PR): (302, None, {"Location": f"{elsewhere.base}/2.0/steal"})}
        with Stand(routes(target), "Authorization", f"Bearer {TOKEN}") as stand:
            with pytest.raises(GitHubError, match="redirect"):
                host_for(stand).read_change(None, 7)
        assert elsewhere.requests == []


def test_a_repository_name_must_be_workspace_and_repository():
    with pytest.raises(GitHubError):
        host_bitbucket.BitbucketHost("https://api.bitbucket.org/2.0", "onlyone", TOKEN)
    with pytest.raises(GitHubError, match="https"):
        host_bitbucket.BitbucketHost("http://bitbucket.example.test/2.0", "a/b", TOKEN)


def test_the_bearer_token_is_only_for_the_bitbucket_host(monkeypatch, tmp_path):
    import anka.github as github
    from anka import code_host

    monkeypatch.setenv("BITBUCKET_TOKEN", "from-env")
    monkeypatch.setattr(code_host, "origin_host", lambda root: "bitbucket.org")
    monkeypatch.setattr(
        github, "_run", lambda command, root, timeout=120.0: "https://bitbucket.org/team/repo.git"
    )
    host = host_bitbucket.BitbucketHost.for_origin(tmp_path)
    assert host.token == "from-env" and host.base == "https://api.bitbucket.org/2.0"
    assert isinstance(code_host.for_root(tmp_path), host_bitbucket.BitbucketHost)
