# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/commit and /pr: Anka reads the changes and saves them on one yes. Real git repositories in
tmp_path; a stand-in for GitHub's command-line tool (never the real one)."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from anka import commit_core
from anka.cli import save_work

pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="needs git"),
    pytest.mark.skipif(sys.platform == "win32", reason="the stand-in tool is a shell script"),
]


def git(root, *args):
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "person@example.com")
    git(root, "config", "user.name", "Person")
    (root / "a.py").write_text("print('one')\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start the project")
    return root


class Talk:
    """The screen in a test: answers in order; every line said is kept."""

    def __init__(
        self, answers=(), words="", fails=False, typed=(), requests=("make the total right",)
    ):
        self.answers = list(answers)
        self.questions = []
        self.said = []
        self.words = words
        self.fails = fails
        self.typed = list(typed)
        self.requests = list(requests)
        self.prompts = []
        self.shapes = []

    def make(self):
        async def ask(question, options):
            self.questions.append((question, [value for value, _label, _key in options]))
            return self.answers.pop(0) if self.answers else ""

        async def typed(_title):
            return self.typed.pop(0) if self.typed else ""

        def say(text, _style):
            self.said.append(text)

        async def write(system, text, shape):
            self.prompts.append(text)
            self.shapes.append(shape)
            if self.fails:
                raise RuntimeError("no model")
            first, _, rest = self.words.partition("\n")
            if shape is save_work.REQUEST_SCHEMA:
                return json.dumps({"title": first, "body": rest.strip()})
            return json.dumps({"message": first})

        return save_work.Talk(ask, typed, say, write, requests=self.requests)


def run(coro):
    return asyncio.run(coro)


def last_commit_files(root):
    """The files of the last commit, read with -z so that names come as they are."""
    listed = subprocess.run(
        ["git", "-C", str(root), "show", "-z", "--no-renames", "--name-only", "--format=", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [name for name in listed.split("\0") if name]


def test_nothing_changed_says_so_in_one_line(repo):
    talk = Talk()
    run(save_work.commit(talk.make(), repo))
    assert talk.said == ["Nothing has changed since the last save."]
    assert talk.questions == []


def test_saves_the_changed_file_with_the_model_message_after_one_yes(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Fix the printed total\n")
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%s") == "Fix the printed total"
    assert last_commit_files(repo) == ["a.py"]
    assert talk.questions == [("Save these changes?", ["", "yes", "change"])]


def test_no_is_the_default_and_nothing_is_saved(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    before = git(repo, "rev-parse", "HEAD")
    talk = Talk(answers=[""], words="Fix it")
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "rev-parse", "HEAD") == before
    assert "Nothing was saved." in talk.said


def test_secrets_build_output_and_keys_are_left_out_and_named(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    (repo / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "a.cpython-312.pyc").write_bytes(b"\0\1")
    (repo / "keys.py").write_text('KEY = "AKIA1234567890ABCDEF"\n', encoding="utf-8")
    (repo / "big.bin").write_bytes(b"0" * (save_work.MAX_FILE_BYTES + 1))
    talk = Talk(answers=["yes"], words="Change the printed text")
    run(save_work.commit(talk.make(), repo))
    assert last_commit_files(repo) == ["a.py"]
    shown = "\n".join(talk.said)
    assert "Left out, .env: it may hold a secret" in shown
    assert "build output" in shown
    assert "Left out, keys.py: it holds a key" in shown
    assert "Left out, big.bin: it is very large" in shown
    assert git(repo, "status", "--porcelain").count("\n") >= 3


def test_turkish_names_with_spaces_and_quotes_keep_their_sizes(repo):
    (repo / "ürün listesi.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (repo / 'say "tamam".py').write_text("x\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Add the product list")
    run(save_work.commit(talk.make(), repo))
    assert sorted(last_commit_files(repo)) == sorted(["ürün listesi.py", 'say "tamam".py'])
    shown = "\n".join(talk.said)
    assert "ürün listesi.py  +2 -0" in shown
    assert "+1 -0" in shown


def test_a_model_answer_with_attribution_gets_the_plain_message(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Generated with Claude: change")
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%s") == "make the total right"


def test_without_a_model_the_message_is_the_persons_last_real_request(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], fails=True, requests=["/commit", "ürün listesini düzelt"])
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%s") == "ürün listesini düzelt"


def test_without_a_request_the_message_names_the_files(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], fails=True, requests=["/commit"])
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%s") == "Update a.py"


def test_an_attribution_free_message_naming_a_tool_is_kept(repo):
    assert save_work.clean_message("Add the Claude adapter") == "Add the Claude adapter"
    assert save_work.clean_message("Co-authored-by: Someone <x@y>") == ""


def test_a_typed_message_longer_than_72_characters_is_kept_as_written(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    long = "Print the sum of the cart including the tax and the discount for every item in it\n\nDetails here."
    talk = Talk(answers=["change", "yes"], words="Old", typed=[long])
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%B").strip() == long.strip()


def test_a_typed_hint_is_kept_as_a_wish_for_the_text(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.commit(talk.make(), repo, "say the new number"))
    assert "say the new number" in talk.prompts[0]


def test_changing_the_message_asks_again_and_saves_the_new_one(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["change", "yes"], words="Old words", typed=["Print the second number"])
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "log", "-1", "--format=%s") == "Print the second number"


def test_only_what_the_person_staged_is_saved_and_it_is_said(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    (repo / "b.txt").write_text("new\n", encoding="utf-8")
    git(repo, "add", "b.txt")
    talk = Talk(answers=["yes"], words="Add b")
    run(save_work.commit(talk.make(), repo))
    assert last_commit_files(repo) == ["b.txt"]
    assert "You had already staged files, so only those are saved: 1" in talk.said
    assert git(repo, "status", "--porcelain") == "M a.py"


def test_a_partly_staged_file_saves_the_staged_version_only(repo):
    (repo / "a.py").write_text("print('staged')\n", encoding="utf-8")
    git(repo, "add", "a.py")
    (repo / "a.py").write_text("print('not yet')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print staged")
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "show", "HEAD:a.py") == "print('staged')"
    assert (repo / "a.py").read_text(encoding="utf-8") == "print('not yet')\n"


def test_a_staged_file_that_must_be_left_out_stops_the_save(repo):
    (repo / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    git(repo, "add", ".env")
    talk = Talk(answers=["yes"])
    run(save_work.commit(talk.make(), repo))
    assert talk.questions == []
    assert "A file you staged is left out, so nothing is saved: .env" in talk.said
    assert git(repo, "rev-parse", "--quiet", "--verify", "HEAD") == git(repo, "rev-parse", "HEAD")
    assert git(repo, "log", "--oneline").count("\n") == 0


def test_a_staged_rename_saves_both_names(repo):
    git(repo, "mv", "a.py", "b.py")
    talk = Talk(answers=["yes"], words="Rename the file")
    run(save_work.commit(talk.make(), repo))
    assert sorted(last_commit_files(repo)) == ["a.py", "b.py"]
    assert not (repo / "a.py").exists() and (repo / "b.py").exists()


def test_an_unstaged_delete_and_a_new_file_save_both(repo):
    (repo / "a.py").unlink()
    (repo / "c.py").write_text("x\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Move the code")
    run(save_work.commit(talk.make(), repo))
    assert sorted(last_commit_files(repo)) == ["a.py", "c.py"]


def test_a_folder_that_is_not_a_project_is_offered_one(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "note.txt").write_text("x\n", encoding="utf-8")
    talk = Talk(answers=["yes"])
    run(save_work.commit(talk.make(), folder))
    assert talk.questions[0][0].startswith("This folder is not a Git project yet.")
    assert (folder / ".git").is_dir()
    assert "Done. Type /commit again to save your work." in talk.said


def test_no_on_the_offer_makes_nothing(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    run(save_work.commit(Talk(answers=[""]).make(), folder))
    assert not (folder / ".git").exists()


def test_a_subfolder_of_a_project_works_on_its_own_files_and_never_offers_init(repo):
    sub = repo / "shop"
    sub.mkdir()
    (sub / "cart.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "outside.py").write_text("y = 2\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Add the cart")
    run(save_work.commit(talk.make(), sub))
    assert all(not q.startswith("This folder is not a Git project") for q, _ in talk.questions)
    assert last_commit_files(repo) == ["shop/cart.py"]
    assert (repo / "outside.py").exists()
    assert "+1 -0" in "\n".join(talk.said) and "cart.py" in "\n".join(talk.said)


def test_a_merge_in_progress_is_said_and_stops(repo):
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    (repo / ".git" / "MERGE_HEAD").write_text(
        git(repo, "rev-parse", "HEAD") + "\n", encoding="utf-8"
    )
    talk = Talk(answers=["yes"])
    run(save_work.commit(talk.make(), repo))
    assert talk.questions == []
    assert "A merge or a rebase is still in progress: finish it first." in talk.said


def test_the_person_hooks_run_before_a_save(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'the check failed' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    before = git(repo, "rev-parse", "HEAD")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.commit(talk.make(), repo))
    assert git(repo, "rev-parse", "HEAD") == before
    assert "the check failed" in "\n".join(talk.said)
    assert git(repo, "diff", "--cached", "--name-only").strip() == ""  # Nothing stays staged.


def test_a_key_that_a_later_commit_removed_is_not_sent(online):
    repo = online.repo
    git(repo, "switch", "-q", "-c", "feature")
    (repo / "keys.py").write_text('KEY = "AKIA1234567890ABCDEF"\n', encoding="utf-8")
    git(repo, "add", "keys.py")
    git(repo, "commit", "-q", "-m", "Add keys")
    (repo / "keys.py").write_text("KEY = None\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Take the key out")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert "Not sent: keys.py, because it holds a key." in talk.said
    assert git(online.bare, "branch", "--list", "feature").strip() == ""


def test_a_company_rule_that_forbids_commits_is_said(repo, monkeypatch):
    from anka.company import rules as company_rules

    monkeypatch.setattr(
        company_rules,
        "denied_here",
        lambda rule: "A company or computer rule does not allow committing.",
    )
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"])
    run(save_work.commit(talk.make(), repo))
    assert talk.questions == []
    assert "A company or computer rule does not allow committing." in talk.said


def test_a_stop_flag_stops_a_running_program_at_once():
    event = threading.Event()
    event.set()
    token = commit_core.STOP.set(event)
    try:
        with pytest.raises(ValueError, match="Stopped by you"):
            commit_core.run(
                [sys.executable, "-c", "import time; time.sleep(30)"], False, dict(os.environ)
            )
    finally:
        commit_core.STOP.reset(token)


# /pr with a stand-in tool. ---------------------------------------------------------------------

STAND_IN = """#!/bin/sh
echo "$@" >> "{log}"
case "$1 $2" in
  "auth status") exit 0;;
  "repo view")
    case "$*" in
      *nameWithOwner*) echo "$FORK_JSON"; exit 0;;
      *defaultBranchRef*) echo main; exit 0;;
    esac;;
  "pr list") echo "${{GH_OPEN:-}}"; exit 0;;
  "pr create") echo "https://github.com/someone/project/pull/7"; exit 0;;
esac
exit 1
"""
PLAIN_JSON = '{"nameWithOwner": "someone/project", "isFork": false, "parent": null, "owner": {"login": "someone"}}'
FORK_JSON = (
    '{"nameWithOwner": "me/project", "isFork": true, '
    '"parent": {"name": "project", "owner": {"login": "someone"}}, "owner": {"login": "me"}}'
)


@pytest.fixture
def online(tmp_path, repo, monkeypatch):
    """A GitHub project whose online copy is a bare folder; the stand-in tool records its calls."""
    bare = tmp_path / "online.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(repo, "remote", "add", "origin", "https://github.com/someone/project.git")
    git(repo, "remote", "set-url", "--push", "origin", str(bare))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    stand_in = tmp_path / "stand-in"
    stand_in.mkdir()
    log = tmp_path / "gh.log"
    script = stand_in / "gh"
    script.write_text(STAND_IN.format(log=log), encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stand_in}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FORK_JSON", PLAIN_JSON)
    monkeypatch.delenv("GH_OPEN", raising=False)
    return SimpleNamespace(bare=bare, log=log, repo=repo)


def calls(log):
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_pr_saves_on_a_fresh_branch_sends_it_and_opens_the_request(online):
    repo = online.repo
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two\n\nThe number is now two.")
    run(save_work.open_request(talk.make(), repo))
    branch = git(repo, "branch", "--show-current")
    assert branch.startswith("anka/")
    assert git(repo, "rev-parse", "HEAD") == git(online.bare, "rev-parse", branch)
    assert git(online.bare, "rev-parse", "main") != git(repo, "rev-parse", "HEAD")
    assert any(
        line.startswith("pr create -R someone/project --base=main --head=" + branch)
        for line in calls(online.log)
    )
    assert "Request opened: https://github.com/someone/project/pull/7" in talk.said
    assert "Project: someone/project" in talk.said
    assert talk.questions[-1][0].startswith(
        "Send it to GitHub and open a request? Everyone who can see someone/project"
    )


def test_pr_answer_no_pushes_nothing(online):
    repo = online.repo
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    before = git(online.bare, "rev-parse", "main")
    talk = Talk(answers=[""], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert git(online.bare, "rev-parse", "main") == before
    assert all(not line.startswith("pr create") for line in calls(online.log))
    assert "Nothing was sent." in talk.said
    assert git(repo, "branch", "--show-current") == "main"


def test_a_fork_names_the_project_that_shows_the_request(online, monkeypatch):
    monkeypatch.setenv("FORK_JSON", FORK_JSON)
    repo = online.repo
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert "Project: someone/project" in talk.said
    assert (
        "This project is a fork. The request goes to someone/project, from your copy." in talk.said
    )
    branch = git(repo, "branch", "--show-current")
    assert any(
        line.startswith(f"pr create -R someone/project --base=main --head=me:{branch}")
        for line in calls(online.log)
    )


def test_pr_with_an_open_request_only_pushes(online, monkeypatch):
    repo = online.repo
    git(repo, "switch", "-q", "-c", "anka/feature")
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    monkeypatch.setenv("GH_OPEN", "https://github.com/someone/project/pull/3")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert all(not line.startswith("pr create") for line in calls(online.log))
    assert "Sent to the open request: https://github.com/someone/project/pull/3" in talk.said
    assert git(online.bare, "rev-parse", "anka/feature") == git(repo, "rev-parse", "HEAD")


def test_pr_never_pushes_to_the_default_branch(online):
    repo = online.repo
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert git(repo, "branch", "--show-current") != "main"


def test_a_refused_commit_goes_back_to_the_branch_and_removes_the_empty_one(online):
    repo = online.repo
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'the check failed' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    assert git(repo, "branch", "--show-current") == "main"
    assert "anka/" not in git(repo, "branch", "--list")
    assert "the check failed" in "\n".join(talk.said)


def test_a_failed_push_says_where_the_saved_work_is(online):
    repo = online.repo
    git(repo, "remote", "set-url", "--push", "origin", str(online.repo / "no-such.git"))
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"], words="Print two")
    run(save_work.open_request(talk.make(), repo))
    branch = git(repo, "branch", "--show-current")
    said = "\n".join(talk.said)
    assert "Not sent:" in said
    assert f"The work is saved on branch {branch} on this computer." in said


def test_a_key_in_a_commit_that_would_be_sent_stops_the_push(online):
    repo = online.repo
    (repo / "keys.py").write_text('KEY = "AKIA1234567890ABCDEF"\n', encoding="utf-8")
    git(repo, "add", "keys.py")
    git(repo, "commit", "-q", "-m", "Add keys")
    before = git(online.bare, "rev-parse", "main")
    talk = Talk(answers=["yes"])
    run(save_work.open_request(talk.make(), repo))
    assert "Not sent: keys.py, because it holds a key." in talk.said
    assert git(online.bare, "rev-parse", "main") == before
    assert all(not line.startswith("pr create") for line in calls(online.log))


def test_a_company_rule_on_publishing_stops_the_request(online, monkeypatch):
    from anka.company import rules as company_rules

    monkeypatch.setattr(
        company_rules,
        "denied_here",
        lambda rule: "A company or computer rule does not allow publishing.",
    )
    (online.repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"])
    run(save_work.open_request(talk.make(), online.repo))
    assert talk.questions == []
    assert "A company or computer rule does not allow publishing." in talk.said


def test_a_host_that_only_starts_with_github_is_refused(online):
    repo = online.repo
    git(repo, "remote", "set-url", "origin", "https://github.com.example.org/someone/project.git")
    (repo / "a.py").write_text("print('two')\n", encoding="utf-8")
    talk = Talk(answers=["yes"])
    run(save_work.open_request(talk.make(), repo))
    assert "Anka opens requests on GitHub only, for now." in "\n".join(talk.said)
    assert talk.questions == []


def test_pr_with_nothing_new_says_so(online):
    talk = Talk()
    run(save_work.open_request(talk.make(), online.repo))
    assert "Nothing new to send" in "\n".join(talk.said)
    assert talk.questions == []


def test_pr_without_a_remote_says_what_to_do(repo):
    talk = Talk()
    run(save_work.open_request(talk.make(), repo))
    assert "is not connected to an online copy yet" in "\n".join(talk.said)
    assert talk.questions == []


def test_pr_without_the_tool_says_the_one_step(online, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    talk = Talk()
    run(save_work.open_request(talk.make(), online.repo))
    assert "cli.github.com" in "\n".join(talk.said)
    assert talk.questions == []


def test_a_brace_is_not_a_message_and_a_long_explanation_is_not_taken():
    assert save_work.clean_message("{") == ""
    assert save_work.clean_message("We are given a diff that adds a number.\n") == ""
    assert (
        save_work.clean_message("Here is the message:\nAdd the third number")
        == "Add the third number"
    )
    assert save_work.clean_message('"Print the sum of three"') == "Print the sum of three"
    assert save_work.clean_message("Message: Fix the total") == "Fix the total"
    assert save_work._plain('{"message": ') == ""
