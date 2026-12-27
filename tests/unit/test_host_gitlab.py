# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""GitLab merge requests: read, comment, post a review; against a strict stand-in server only."""

import pytest

from anka import host_gitlab, host_rest
from anka.github import GitHubError
from tests.unit.standin_hosts import Stand

TOKEN = "stand-in-token"
PROJECT = "group%2Fsub%2Frepo"
MR = {
    "iid": 4,
    "title": "Add the tally",
    "web_url": "https://gitlab.example.test/group/sub/repo/-/merge_requests/4",
    "state": "opened",
    "target_branch": "main",
    "sha": "b" * 40,
    "source_project_id": 9,
    "target_project_id": 9,
    "diff_refs": {"base_sha": "a" * 40, "start_sha": "a" * 40, "head_sha": "b" * 40},
}


def routes(extra=None):
    base = {
        ("GET", f"/api/v4/projects/{PROJECT}/merge_requests/4"): (200, MR, {}),
        ("GET", "/api/v4/user"): (200, {"username": "reviewer"}, {}),
    }
    base.update(extra or {})
    return base


def host_for(stand, token=TOKEN):
    return host_gitlab.GitLabHost(f"{stand.base}/api/v4", "group/sub/repo", token, local_ok=True)


def test_the_project_path_comes_from_the_origin_address():
    assert host_gitlab.project_path("https://gitlab.com/group/sub/repo.git") == "group/sub/repo"
    assert host_gitlab.project_path("git@gitlab.com:group/repo.git") == "group/repo"


def test_a_merge_request_is_read_with_its_branch_and_head():
    with Stand(routes(), "PRIVATE-TOKEN", TOKEN) as stand:
        change = host_for(stand).read_change(None, 4)
    assert (change.number, change.title, change.state) == (4, "Add the tally", "OPEN")
    assert change.base == "main" and change.head_sha == "b" * 40
    assert change.head_ref == "refs/merge-requests/4/head" and not change.cross_repository
    request = stand.requests[0]
    assert request["headers"]["private-token"] == TOKEN and request["query"] == ""


def test_comments_are_read_page_by_page_and_shaped_like_github():
    pages = {
        "page=1": [{"author": {"username": "reviewer"}, "body": "anka-finding:abc"}],
        "page=2": [],
    }

    def notes(record):
        return 200, pages[record["query"].split("&")[1]], {}

    with Stand(
        routes({("GET", f"/api/v4/projects/{PROJECT}/merge_requests/4/notes"): notes}),
        "PRIVATE-TOKEN",
        TOKEN,
    ) as stand:
        items = host_for(stand).comments(None, 4)
    assert items == [{"user": {"login": "reviewer"}, "body": "anka-finding:abc"}]


def test_a_review_is_posted_as_positioned_discussions_then_one_note():
    posted = []

    def discussion(record):
        posted.append(record["body"])
        return 201, {}, {}

    def note(record):
        posted.append(record["body"])
        return 201, {}, {}

    extra = {
        ("POST", f"/api/v4/projects/{PROJECT}/merge_requests/4/discussions"): discussion,
        ("POST", f"/api/v4/projects/{PROJECT}/merge_requests/4/notes"): note,
    }
    comment = {"path": "calc.py", "line": 2, "side": "RIGHT", "body": "**important**: wrong"}
    with Stand(routes(extra), "PRIVATE-TOKEN", TOKEN) as stand:
        host_for(stand).post_review(None, 4, "Summary", [comment], "b" * 40)
    assert posted[0]["position"] == {
        "position_type": "text",
        "base_sha": "a" * 40,
        "start_sha": "a" * 40,
        "head_sha": "b" * 40,
        "new_path": "calc.py",
        "new_line": 2,
    }
    assert posted[1] == {"body": "Summary"}


def test_a_wrong_token_is_refused_and_nothing_is_read():
    with Stand(routes(), "PRIVATE-TOKEN", TOKEN) as stand:
        with pytest.raises(GitHubError, match="answered 401"):
            host_for(stand, token="wrong").read_change(None, 4)


def test_a_redirect_is_not_followed_and_the_token_stays_home():
    with Stand({}, "PRIVATE-TOKEN", TOKEN) as elsewhere:
        with Stand(
            routes(
                {
                    ("GET", f"/api/v4/projects/{PROJECT}/merge_requests/4"): (
                        302,
                        None,
                        {"Location": f"{elsewhere.base}/steal"},
                    )
                }
            ),
            "PRIVATE-TOKEN",
            TOKEN,
        ) as stand:
            with pytest.raises(GitHubError, match="redirect"):
                host_for(stand).read_change(None, 4)
        assert elsewhere.requests == []


def test_a_plain_http_address_is_refused_outside_the_loopback():
    with pytest.raises(GitHubError, match="https"):
        host_gitlab.GitLabHost("http://gitlab.example.test/api/v4", "g/r", TOKEN)
    assert (
        host_rest.secure_base("https://gitlab.example.test/api/v4/")
        == "https://gitlab.example.test/api/v4"
    )


def test_an_empty_project_path_is_refused():
    with pytest.raises(GitHubError):
        host_gitlab.GitLabHost("https://gitlab.com/api/v4", "", TOKEN)


def test_the_token_comes_from_the_environment_only_for_gitlab(monkeypatch, tmp_path):
    from anka import code_host

    monkeypatch.setenv("GITLAB_TOKEN", "from-env")
    monkeypatch.setattr(code_host, "origin_host", lambda root: "gitlab.com")
    import anka.github as github

    monkeypatch.setattr(
        github, "_run", lambda command, root, timeout=120.0: "https://gitlab.com/group/repo.git"
    )
    host = host_gitlab.GitLabHost.for_origin(tmp_path)
    assert host.token == "from-env" and host.base == "https://gitlab.com/api/v4"
    assert isinstance(code_host.for_root(tmp_path), host_gitlab.GitLabHost)
