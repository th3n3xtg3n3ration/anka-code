# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Azure DevOps pull requests: read, comment, post a review; against a strict stand-in server."""

import base64

import pytest

from anka import host_azure
from anka.github import GitHubError
from tests.unit.standin_hosts import Stand

PAT = "stand-in-pat"
AUTH = "Basic " + base64.b64encode(f":{PAT}".encode()).decode()
REPO = "/org/project/_apis/git/repositories/repo"
PULL = {
    "pullRequestId": 7,
    "title": "Add the tally",
    "status": "active",
    "sourceRefName": "refs/heads/tally",
    "targetRefName": "refs/heads/main",
    "lastMergeSourceCommit": {"commitId": "d" * 40},
}


def host_for(stand, token=PAT):
    return host_azure.AzureHost(f"{stand.base}{REPO}", stand.base + "/org", token, local_ok=True)


def routes(extra=None):
    base = {
        ("GET", f"{REPO}/pullrequests/7"): (200, PULL, {}),
        ("GET", "/org/_apis/connectionData"): (
            200,
            {"authenticatedUser": {"uniqueName": "reviewer"}},
            {},
        ),
    }
    base.update(extra or {})
    return base


def test_the_organization_project_and_repository_come_from_the_address():
    assert host_azure.locate("https://dev.azure.com/org/project/_git/repo") == (
        "org",
        "project",
        "repo",
    )
    assert host_azure.locate("https://org@dev.azure.com/org/my%20project/_git/repo") == (
        "org",
        "my project",
        "repo",
    )
    assert host_azure.locate("git@ssh.dev.azure.com:v3/org/project/repo") == (
        "org",
        "project",
        "repo",
    )
    with pytest.raises(GitHubError):
        host_azure.locate("https://dev.azure.com/org/project")


def test_a_pull_request_is_read_with_its_branches_and_head():
    with Stand(routes(), "Authorization", AUTH) as stand:
        change = host_for(stand).read_change(None, 7)
    assert (change.number, change.title, change.state) == (7, "Add the tally", "OPEN")
    assert change.base == "main" and change.head_sha == "d" * 40
    assert change.head_ref == "refs/heads/tally"


def test_threads_are_read_as_comments_shaped_like_github():
    threads = {
        "value": [
            {"comments": [{"author": {"uniqueName": "reviewer"}, "content": "anka-finding:f1"}]}
        ]
    }
    with Stand(
        routes({("GET", f"{REPO}/pullrequests/7/threads"): (200, threads, {})}),
        "Authorization",
        AUTH,
    ) as stand:
        items = host_for(stand).comments(None, 7)
    assert items == [{"user": {"login": "reviewer"}, "body": "anka-finding:f1"}]


def test_each_finding_is_a_thread_on_its_line_and_the_summary_one_without_place():
    threads = []

    def thread(record):
        threads.append(record["body"])
        return 201, {}, {}

    finding = {"path": "calc.py", "line": 2, "body": "**important**: wrong"}
    extra = {("POST", f"{REPO}/pullrequests/7/threads"): thread}
    with Stand(routes(extra), "Authorization", AUTH) as stand:
        host_for(stand).post_review(None, 7, "Summary", [finding], "d" * 40)
    inline, summary = threads
    assert inline["threadContext"] == {
        "filePath": "/calc.py",
        "rightFileStart": {"line": 2, "offset": 1},
        "rightFileEnd": {"line": 2, "offset": 1},
    }
    assert inline["comments"][0]["content"] == "**important**: wrong"
    assert "threadContext" not in summary and summary["comments"][0]["content"] == "Summary"


def test_the_signed_in_account_is_read_from_the_organization():
    with Stand(routes(), "Authorization", AUTH) as stand:
        assert host_for(stand).signed_in(None) == "reviewer"


def test_a_wrong_pat_is_refused():
    with Stand(routes(), "Authorization", AUTH) as stand:
        with pytest.raises(GitHubError, match="answered 401"):
            host_for(stand, token="nope").read_change(None, 7)


def test_a_redirect_is_not_followed():
    with Stand({}, "Authorization", AUTH) as elsewhere:
        target = {
            ("GET", f"{REPO}/pullrequests/7"): (302, None, {"Location": f"{elsewhere.base}/steal"})
        }
        with Stand(routes(target), "Authorization", AUTH) as stand:
            with pytest.raises(GitHubError, match="redirect"):
                host_for(stand).read_change(None, 7)
        assert elsewhere.requests == []


def test_the_pat_is_only_for_azure(monkeypatch, tmp_path):
    import anka.github as github
    from anka import code_host

    monkeypatch.setenv("AZURE_DEVOPS_TOKEN", "from-env")
    monkeypatch.setattr(code_host, "origin_host", lambda root: "dev.azure.com")
    monkeypatch.setattr(
        github,
        "_run",
        lambda command, root, timeout=120.0: "https://dev.azure.com/org/project/_git/repo",
    )
    host = host_azure.AzureHost.for_origin(tmp_path)
    assert (
        host.token == "from-env"
        and host.base == "https://dev.azure.com/org/project/_apis/git/repositories/repo"
    )
    assert isinstance(code_host.for_root(tmp_path), host_azure.AzureHost)
