# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/pr follow` with a fake gh and a local bare repository as remote: nothing reaches GitHub."""

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.cli import follow
from anka.cli.follow import Follow, command, drive, read_pull
from anka.execution.validation import ValidationStatus
from anka.github import _run
from anka.pull_comments import Comment, Item, PullComments


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def make_repo(tmp_path: Path):
    """A clone on branch feat whose remote is a bare repository, with feat pushed."""
    bare = tmp_path / "remote.git"
    work = tmp_path / "work"
    bare.mkdir()
    git(bare, "init", "-q", "--bare")
    work.mkdir()
    git(work, "init", "-q")
    git(work, "symbolic-ref", "HEAD", "refs/heads/feat")
    git(work, "config", "user.email", "dev@example.test")
    git(work, "config", "user.name", "Dev")
    (work / "a.txt").write_text("one\n")
    git(work, "add", "a.txt")
    git(work, "commit", "-q", "-m", "start")
    git(work, "remote", "add", "origin", str(bare))
    git(work, "push", "-q", "-u", "origin", "feat")
    return work, bare


def head(work: Path) -> str:
    return _run(["git", "rev-parse", "HEAD"], work)


def remote_head(work: Path, branch: str = "feat") -> str:
    return _run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], work).split()[0]


class Github:
    """What gh says about the pull request and its checks; the git calls are real."""

    def __init__(self, work, failing=False, state="OPEN", mergeable="MERGEABLE"):
        self.work = work
        self.failing = failing
        self.state = state
        self.mergeable = mergeable
        self.comment_ids = []
        self.branch = "feat"

    def __call__(self, argv, cwd):
        if argv[:2] == ["gh", "pr"]:
            return json.dumps(
                {
                    "number": 12,
                    "state": self.state,
                    "headRefName": "feat",
                    "isCrossRepository": False,
                    "mergeable": self.mergeable,
                    "comments": [{"id": i, "viewerDidAuthor": False} for i in self.comment_ids],
                    "reviews": [],
                }
            )
        if argv[:2] == ["gh", "run"]:
            runs = []
            if self.failing:
                runs.append(
                    {
                        "databaseId": 1,
                        "headSha": head(self.work),
                        "workflowName": "CI",
                        "workflowDatabaseId": 7,
                        "event": "push",
                        "status": "completed",
                        "conclusion": "failure",
                    }
                )
            return json.dumps(runs)
        return _run(argv, cwd)


def turn(changed=("a.txt",), status="done", validation=None, cost=0.1):
    return SimpleNamespace(
        status=status,
        changed=list(changed),
        mixed=[],
        validation=validation,
        usage=SimpleNamespace(cost_usd=cost),
    )


def edit(work: Path, text: str):
    (work / "a.txt").write_text(text)


def run_follow(watcher, work, github, fire, sleeps=3, busy=lambda: False):
    """Drive the follow for a few looks, with sleeps that count instead of waiting."""
    told = []
    count = 0

    async def sleep(_seconds):
        nonlocal count
        count += 1
        if count >= sleeps:
            watcher.stop("test ends")

    asyncio.run(drive(watcher, work, busy, fire, told.append, run=github, sleep=sleep, poll=0.0))
    return told


@pytest.fixture(autouse=True)
def no_comments(monkeypatch):
    """Without a test of its own, a pull request has no review comments."""
    monkeypatch.setattr(
        follow,
        "read_pull_comments",
        lambda root, number, everyone=False: PullComments(12, "title", "url"),
    )


def checks(names="CI"):
    return SimpleNamespace(names=[names], request=f"REQUEST {names}")


def test_command_reads_the_forms_and_leaves_hints_to_pr():
    assert command("follow") == ("start", "")
    assert command("follow 12") == ("start", "12")
    assert command("follow #12") == ("start", "12")
    assert command("follow stop") == ("stop", "")
    assert command("follow the login page") is None
    assert command("the login page") is None
    assert command("") is None


def test_read_pull_leaves_out_own_comments(tmp_path):
    def run(argv, cwd):
        assert argv == ["gh", "pr", "view", "--json", argv[-1]]
        return json.dumps(
            {
                "number": 3,
                "state": "OPEN",
                "headRefName": "feat",
                "isCrossRepository": False,
                "mergeable": "MERGEABLE",
                "comments": [
                    {"id": "b", "viewerDidAuthor": False},
                    {"id": "a", "viewerDidAuthor": True},
                ],
                "reviews": [{"id": "r"}],
            }
        )

    pull = read_pull(tmp_path, "", run)
    assert (pull.number, pull.head, pull.ids) == ("3", "feat", "b,r")


def test_failed_checks_are_repaired_and_pushed(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    fired = []

    async def fire(text, _most):
        fired.append(text)
        edit(work, "two\n")
        return turn()

    watcher = Follow("12", "feat", 5.0)
    told = run_follow(watcher, work, Github(work, failing=True), fire, sleeps=1)
    assert fired == ["REQUEST CI"]
    assert remote_head(work) == head(work)
    assert any("Pushed to feat" in line for line in told)


def test_a_repair_the_console_already_committed_is_pushed(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())

    async def fire(text, _most):
        edit(work, "two\n")
        git(work, "commit", "-q", "-am", "the console's own commit")
        return turn()

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == head(work)
    assert any("Pushed to feat" in line for line in told)


def test_commits_not_yet_on_github_stop_a_repair(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    edit(work, "local only\n")
    git(work, "commit", "-q", "-am", "not pushed")

    async def fire(text, _most):
        raise AssertionError("commits that are not on GitHub are not repaired over")

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 2)
    assert any("not on GitHub yet" in line for line in told)


def test_failed_tests_keep_the_repair_here(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    before = remote_head(work)

    async def fire(text, _most):
        edit(work, "two\n")
        failed = SimpleNamespace(status=ValidationStatus.FAILED)
        return turn(validation=failed)

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == before
    assert any("tests failed" in line for line in told)


def test_a_dirty_folder_is_never_repaired(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    (work / "mine.txt").write_text("my own work\n")

    async def fire(text, _most):
        raise AssertionError("a dirty folder must not start a repair")

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 2)
    assert any("Uncommitted" in line for line in told)


def test_the_same_failure_after_a_repair_stops(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    fired = []

    async def fire(text, _most):
        fired.append(text)
        edit(work, f"change {len(fired)}\n")
        return turn()

    watcher = Follow("12", "feat", 5.0)
    run_follow(watcher, work, Github(work, failing=True), fire, sleeps=5)
    assert len(fired) == 1
    assert watcher.reason == follow.REASON_SAME


def test_a_new_trusted_comment_starts_one_repair(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    old = Item("comment", [Comment("owner", "old remark")])
    new = Item("comment", [Comment("maria", "rename x to y")])
    found = [old]
    asked = []

    def reader(root, number, everyone=False):
        asked.append(everyone)
        return PullComments(12, "title", "url", items=list(found))

    monkeypatch.setattr(follow, "read_pull_comments", reader)
    github = Github(work)
    fired = []

    async def fire(text, _most):
        fired.append(text)
        edit(work, "renamed\n")
        return turn()

    def add_comment(seconds):
        found.append(new)
        github.comment_ids = ["c1"]
        return asyncio.sleep(0)

    watcher = Follow("12", "feat", 5.0)
    calls = 0

    async def sleep(_seconds):
        nonlocal calls
        calls += 1
        if calls == 1:
            await add_comment(0)
        if calls >= 3:
            watcher.stop("test ends")

    asyncio.run(drive(watcher, work, lambda: False, fire, lambda _t: None, github, sleep, 0.0))
    assert len(fired) == 1
    assert "rename x to y" in fired[0]
    assert "old remark" not in fired[0]
    assert asked and not any(asked)  # Only people with write access: everyone is False.


def test_a_merged_pull_request_ends_the_following(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)

    async def fire(text, _most):
        raise AssertionError("a merged pull request needs no repair")

    watcher = Follow("12", "feat", 5.0)
    told = run_follow(watcher, work, Github(work, state="MERGED"), fire, sleeps=3)
    assert watcher.reason == follow.REASON_MERGED
    assert any("merged" in line for line in told)


def test_a_conflict_is_told_once_and_nothing_is_done(tmp_path):
    work, _bare = make_repo(tmp_path)

    async def fire(text, _most):
        raise AssertionError("a conflict is only told")

    told = run_follow(
        Follow("12", "feat", 5.0), work, Github(work, mergeable="CONFLICTING"), fire, 3
    )
    assert sum("conflicts" in line for line in told) == 1


def test_another_checked_out_branch_is_not_repaired(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    git(work, "checkout", "-q", "-b", "other")

    async def fire(text, _most):
        raise AssertionError("only the head branch is repaired")

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 2)
    assert any("own branch" in line for line in told)


def test_a_moved_remote_branch_is_not_pushed(tmp_path, monkeypatch):
    work, bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", "-b", "feat", str(bare), str(other))
    git(other, "config", "user.email", "dev@example.test")
    git(other, "config", "user.name", "Dev")

    async def fire(text, _most):
        edit(work, "mine\n")
        (other / "b.txt").write_text("someone else\n")
        git(other, "add", "b.txt")
        git(other, "commit", "-q", "-m", "other")
        git(other, "push", "-q", "origin", "feat")
        return turn()

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == head(other)
    assert any("has moved" in line for line in told)


def test_five_rounds_then_it_stops(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    comments = []

    def reader(root, number, everyone=False):
        items = [Item("comment", [Comment("maria", text)]) for text in comments]
        return PullComments(12, "title", "url", items=items)

    monkeypatch.setattr(follow, "read_pull_comments", reader)
    github = Github(work)
    fired = []

    async def fire(text, _most):
        fired.append(text)
        edit(work, f"round {len(fired)}\n")
        return turn()

    watcher = Follow("12", "feat", 50.0)

    async def sleep(_seconds):
        # Each look finds one more comment from a person with write access.
        comments.append(f"change {len(comments)}")
        github.comment_ids = [str(i) for i in range(len(comments))]
        if len(comments) >= 12:
            watcher.stop("test ends")

    asyncio.run(drive(watcher, work, lambda: False, fire, lambda _t: None, github, sleep, 0.0))
    assert len(fired) == follow.MAX_ROUNDS
    assert watcher.reason == follow.REASON_ROUNDS


def test_the_users_own_commit_during_a_repair_is_not_pushed(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    before = head(work)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())

    async def fire(text, _most):
        (work / "mine.txt").write_text("not finished\n")
        git(work, "add", "mine.txt")
        git(work, "commit", "-q", "-m", "work in progress")
        edit(work, "two\n")
        return turn()

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == before
    assert any("other changes came in between" in line for line in told)


def test_another_branch_taken_during_a_repair_is_not_pushed(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    before = head(work)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())

    async def fire(text, _most):
        git(work, "checkout", "-q", "-b", "other")
        edit(work, "two\n")
        return turn()

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == before
    assert any("other changes came in between" in line for line in told)


def test_what_the_user_commits_while_anka_waits_is_seen_before_the_repair(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    asked = []

    def busy():
        asked.append(1)
        if len(asked) == 2:
            edit(work, "the user's\n")
            git(work, "commit", "-q", "-am", "the user's own")
        return len(asked) < 3

    async def fire(text, _most):
        raise AssertionError("no repair on top of commits that are not on GitHub")

    watcher = Follow("12", "feat", 5.0)
    told = run_follow(watcher, work, Github(work, failing=True), fire, 3, busy)
    assert any("commits not on GitHub yet" in line for line in told)


def test_a_change_of_what_github_runs_waits_for_the_user(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    before = head(work)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())

    async def fire(text, _most):
        (work / ".github" / "workflows").mkdir(parents=True)
        (work / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
        return turn([".github/workflows/ci.yml"])

    told = run_follow(Follow("12", "feat", 5.0), work, Github(work, failing=True), fire, 1)
    assert remote_head(work) == before and head(work) != before
    assert any("decides what GitHub runs" in line for line in told)


def test_a_repair_gets_only_what_is_left_of_the_budget(tmp_path, monkeypatch):
    work, _bare = make_repo(tmp_path)
    monkeypatch.setattr(follow, "read_failed_checks", lambda root: checks())
    given = []

    async def fire(text, most):
        given.append(most)
        edit(work, "two\n")
        return turn(cost=1.5)

    watcher = Follow("12", "feat", 5.0, spent=2.0)
    run_follow(watcher, work, Github(work, failing=True), fire, 1)
    assert given == [3.0] and watcher.spent == 3.5


def test_a_look_that_fails_is_told_once(tmp_path):
    def broken(argv, cwd):
        raise RuntimeError("gh is signed out")

    async def fire(text, _most):
        raise AssertionError

    told = run_follow(Follow("12", "feat", 5.0), tmp_path, broken, fire, 3)
    assert len(told) == 1 and "gh is signed out" in told[0]
