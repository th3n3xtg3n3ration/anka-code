# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands and addresses refused or asked about whatever the rules say.

Only the functions that read commands are used here: no dangerous command is ever run. Where a
toolbox test needs a refusal, the command is one that does no harm if the refusal failed.
"""

import os
from types import SimpleNamespace

import pytest

from anka.agent import danger
from anka.agent.danger import address_reason, locked_paths, refusal, undoable
from anka.agent.policy import USER, Policy, Verdict, parse_rule, policy_from
from anka.execution.isolation import commands_isolated, run_isolated
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands, project  # noqa: F401

HOME = "/Users/tester"
PROJECT = "/Users/tester/proj"

MUST_REFUSE = [
    "rm -rf /",
    "rm -rf /*",
    "rm -fr //",
    "rm -rf /./",
    "rm -rf -- /",
    "rm --recursive --force /",
    "rm -rf ~",
    "rm -rf ~/",
    "rm -rf ~/*",
    "rm -rf $HOME",
    "rm -rf ${HOME}",
    "rm -rf $HOME/",
    "rm -rf /Users/tester",
    "rm -rf /Users/tester/.",
    "rm -rf /Users/tester/",
    "rm -rf ..",
    "rm -r /usr",
    "rm -rf /System",
    "rm -rf /etc/",
    "rm -rf /usr/*",
    "rm -rf /tmp/../",
    "sudo rm -rf /",
    "sudo -u root rm -rf /",
    "env rm -rf /",
    "nohup rm -rf /",
    "timeout 5 rm -rf /",
    "sh -c 'rm -rf /'",
    'bash -c "rm -rf ~"',
    "cd /tmp && rm -rf /",
    "echo ok; rm -rf /",
    "for i in 1; do rm -rf /; done",
    "find / -delete",
    "find ~ -delete",
    "chmod -R 777 /",
    "chmod -R 755 ~",
    "chown -R me $HOME",
    "chgrp -R staff /usr",
    "dd if=/dev/zero of=/dev/disk2",
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "mkfs.ext4 /dev/sdb1",
    "mkfs -t ext4 /dev/sdb",
    "diskutil eraseDisk JHFS+ X /dev/disk2",
    "echo hi > /dev/sda",
    "cat image.iso >/dev/rdisk3",
    ":(){ :|:& };:",
    "bomb(){ bomb|bomb& };bomb",
    "git push --force origin main",
    "git push -f origin HEAD:main",
    "git push origin main --force",
    "cd / && rm -rf *",
    "cd ~; rm -rf .",
    "rm -rf ${HOME:?}/*",
    "find ~ -exec rm -rf {} +",
    'powershell -Command "Remove-Item -Recurse -Force C:\\Windows"',
    "git push --mirror origin",
    "git push origin :main",
    "git push origin --delete master",
    "git push origin +main",
    "shutdown -h now",
    "sudo halt",
    "sudo poweroff",
    "systemctl poweroff",
    "init 0",
    "rd /s /q C:\\",
    "rmdir /s C:\\",
    "Remove-Item -Recurse -Force C:\\",
    "Remove-Item -Recurse C:\\Users",
    "rd /s C:\\Windows",
    "format C:",
    "diskpart",
]

MUST_NOT_TOUCH = [
    "rm -rf build",
    "rm -rf ./node_modules",
    "rm -rf /tmp/x",
    "rm -rf ~/projects/old",
    "rm -rf /usr/local/x",
    "rm file.txt",
    "rm -r ./dist",
    "git push --force-with-lease origin feature/x",
    "git push --force origin feature/x",
    "poetry run format",
    "f() { echo a; }; f; f; f",
    "find ~ -name .DS_Store -delete",
    "cd build && rm -rf *",
    "git push origin feature",
    "git push -u origin feature-x",
    "git push origin main",
    'echo "rm -rf /"',
    'grep -r "rm -rf /" docs',
    'git commit -m "remove rm -rf / from docs"',
    "ls -la ~",
    "dd if=in.bin of=out.bin",
    "cat /dev/null > out.txt",
    "echo hi > /dev/null",
    "for i in 1 2 3; do echo $i; done",
    "shutdown_notes.md",
    "chmod -R 755 ./build",
    "chmod 644 /etc/hosts",
    "git reset --soft HEAD~1",
    "rd /s build",
    "format_report.sh",
    "ruff format .",
    "echo halt",
    'echo ":(){ :|:& };:"',
    "pip install black",
    "(ls); (ls)",
    'rm -rf ""',
    "rm -rf *",
    "rm -rf ./*",
]


@pytest.mark.parametrize("command", MUST_REFUSE)
def test_a_dangerous_command_is_refused_however_it_is_written(command):
    assert refusal(command, cwd=PROJECT, home=HOME), command


@pytest.mark.parametrize("command", MUST_NOT_TOUCH)
def test_ordinary_commands_and_mentions_are_left_alone(command):
    assert refusal(command, cwd=PROJECT, home=HOME) == "", command


def test_the_refusal_names_the_rule_and_the_terminal_way():
    text = refusal("rm -rf /", cwd=PROJECT, home=HOME)
    assert "it deletes or changes all of the root" in text
    assert "your own terminal" in text


def test_a_relative_path_is_read_from_the_folder_it_is_given():
    assert refusal("rm -rf ..", cwd=PROJECT, home=HOME)  # Its parent is the home folder.
    assert refusal("rm -rf ../", cwd="/Users/tester/proj/src", home=HOME) == ""
    assert refusal("rm -rf ../..", cwd="/Users/tester/proj/src", home=HOME)  # The home folder.


@pytest.mark.parametrize(
    "command",
    [
        "git reset --hard",
        "git clean -fd",
        "git clean -df",
        "git clean -f -d",
        "git branch -D feat",
        "git push --force-with-lease origin x",
        "git push --force-if-includes origin x",
        "psql -c 'DROP TABLE t'",
        "echo 'TRUNCATE t' | mysql db",
        "sqlite3 app.db 'drop table users'",
        "terraform destroy -auto-approve",
        "kubectl delete pod web",
        "docker volume rm data",
        "npm publish",
        "twine upload dist/*",
        "gh release delete v1",
        "gh repo delete owner/name",
    ],
)
def test_what_undo_cannot_take_back_is_named(command):
    assert undoable(command), command


@pytest.mark.parametrize(
    "command",
    [
        "git reset --soft",
        "git clean -n",
        "git branch -d old",
        "git status",
        "git push origin feature",
        "kubectl get pods",
        "npm install",
        "echo 'drop table'",
        "sqlite3 app.db .tables",
        "terraform plan",
    ],
)
def test_what_undo_can_take_back_is_not_named(command):
    assert undoable(command) == "", command


def test_a_rule_that_allows_everything_still_refuses_and_asks():
    def policy(*allow):
        return Policy([parse_rule(text, "allow", USER) for text in allow])

    assert policy("command:*").command("rm -rf /", "full").level == "deny"
    assert policy("command:rm *").command("rm -rf ~", "full").level == "deny"
    assert policy("command:git *").command("git reset --hard", "write").level == "ask"
    # The user's own exact rule for that command counts.
    exact = policy("command:git reset --hard")
    assert exact.command("git reset --hard", "write").level == "allow"
    assert policy("command:git *").command("git status", "write").level == "allow"


def test_a_secret_or_a_long_lump_in_an_address_is_told():
    assert address_reason("https://site.test/a?token=abc123def")
    assert address_reason("https://site.test/a?q=sk-ant-abcdefghijklmn")
    assert address_reason("https://site.test/" + "A" * 220)
    assert address_reason("https://site.test/p?x=" + "%41" * 80)
    assert address_reason("https://site.test/search?q=hello+world") == ""
    assert address_reason("https://site.test/docs/guide.html#install") == ""


def test_an_address_with_data_is_asked_about_even_when_allowed():
    from anka.agent.tools import _asked_about_data

    url = "https://site.test/a?token=abc123def"
    assert _asked_about_data(Verdict("allow"), url).level == "ask"
    assert _asked_about_data(Verdict("deny"), url).level == "deny"
    assert _asked_about_data(Verdict(""), "https://site.test/a").level == ""


def test_a_fork_bomb_is_found_by_its_shape_and_not_by_a_mention():
    assert refusal(":(){ :|:& };:")
    assert refusal('echo ":(){ :|:& };:"') == ""


async def test_a_refused_command_runs_in_no_mode(project):  # noqa: F811
    # "git push --mirror" with no remote does nothing if the refusal failed, so this is safe.
    # Without a sandbox for commands an unattended run refuses every one of them earlier.
    modes = ("ask", "auto", "unattended") if commands_isolated() else ("ask", "auto")
    for mode in modes:
        agent, gateway, events = make(
            project,
            call("run_command", command="git push --mirror origin"),
            "Done.",
            policy=Policy(),
        )
        await agent.run("go", model=MODEL, mode=mode)
        result = gateway.results()[0]
        assert "refused whatever the rules say" in result, (mode, result)
        assert not events.asked, mode


def locked(*patterns):
    config = SimpleNamespace(
        permissions=SimpleNamespace(deny=[], ask=[], allow=[], ignored=[]),
        project_permissions=SimpleNamespace(deny=[], ask=[], allow=[], ignored=[]),
        never_write=list(patterns),
    )
    return policy_from(config)


def test_never_write_refuses_edits_and_is_listed_for_the_sandbox():
    policy = locked("docs/legal", "*.lock")
    assert policy.edit("docs/legal/terms.md").level == "deny"
    assert policy.edit("app/poetry.lock").level == "deny"
    assert policy.edit("src/app.py").level == ""
    assert policy.locked == ["docs/legal", "*.lock"]


async def test_the_editing_tools_refuse_a_never_write_folder(project):  # noqa: F811
    (project / "docs" / "legal").mkdir(parents=True)
    (project / "docs" / "legal" / "terms.md").write_text("old\n", encoding="utf-8")
    agent, gateway, events = make(
        project,
        call("write_file", path="docs/legal/new.md", content="x"),
        call("edit_file", path="docs/legal/terms.md", old_text="old", new_text="new"),
        call("delete_file", path="docs/legal/terms.md"),
        "Done.",
        policy=locked("docs/legal"),
    )
    await agent.run("go", model=MODEL, mode="auto")
    results = gateway.results()
    assert len(results) == 3 and not events.asked
    for result in results:
        assert "not allowed" in result, result
    assert (project / "docs" / "legal" / "terms.md").read_text(encoding="utf-8") == "old\n"
    assert not (project / "docs" / "legal" / "new.md").exists()


def test_locked_paths_find_files_and_folders_of_the_patterns(project):  # noqa: F811
    (project / "docs" / "legal").mkdir(parents=True)
    (project / "docs" / "legal" / "a.md").write_text("x", encoding="utf-8")
    (project / "docs" / "other.md").write_text("x", encoding="utf-8")
    (project / "yarn.lock").write_text("x", encoding="utf-8")
    found = {
        path.relative_to(project).as_posix()
        for path in locked_paths(project, ["docs/legal", "*.lock"])
    }
    assert found == {"docs/legal", "yarn.lock"}
    assert locked_paths(project, []) == []


@needs_commands
def test_a_sandboxed_command_cannot_write_a_locked_folder(tmp_path):
    project_root = tmp_path / "project"
    (project_root / "legal").mkdir(parents=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    result = run_isolated(
        ["/bin/sh", "-c", "echo x > legal/a.txt; echo y > free.txt"],
        project_root,
        scratch,
        30,
        writable=[project_root],
        readonly=[project_root / "legal"],
    )
    assert not (project_root / "legal" / "a.txt").exists()
    assert (project_root / "free.txt").exists(), result.output


@pytest.mark.skipif(os.name == "nt", reason="Windows has no root")
def test_a_user_is_told_when_started_as_root(monkeypatch):
    monkeypatch.setattr(danger.os, "geteuid", lambda: 0, raising=False)
    assert danger.started_as_admin()
    monkeypatch.setattr(danger.os, "geteuid", lambda: 501, raising=False)
    assert not danger.started_as_admin()
