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
from anka.agent.danger import (
    address_reason,
    address_secret,
    irreversible_tool,
    locked_paths,
    private_words,
    refusal,
    short_secret,
    undoable,
)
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


@pytest.mark.parametrize("command", ["rm -f /tmp/x", "rm ~/notes.txt", "rm ../other/a.py"])
def test_removing_outside_the_project_is_named_as_out_of_undo_reach(command):
    assert "outside the project" in undoable(command, "/Users/tester/proj"), command


@pytest.mark.parametrize("command", ["rm -f src/a.py", "rm -rf build", "rm -- ./x.log"])
def test_removing_inside_the_project_is_left_to_undo(command):
    assert undoable(command, "/Users/tester/proj") == "", command


@pytest.mark.parametrize(
    "name, word",
    [
        ("deleteFile", "delete"),
        ("send_message", "send"),
        ("drop-table", "drop"),
        ("Publish.Package", "publish"),
        ("remove_label", "remove"),
    ],
)
def test_a_tool_whose_name_says_it_cannot_be_undone_is_named(name, word):
    assert irreversible_tool(name) == word


@pytest.mark.parametrize("name", ["list_files", "read_page", "search", "get_status", "resend"])
def test_a_tool_whose_name_says_nothing_of_the_kind_is_not_named(name):
    assert irreversible_tool(name) == ""


def test_an_address_with_a_saved_secret_is_refused_and_one_without_is_not(monkeypatch):
    from anka.agent import tools

    # The keychain is never read in a test: the saved values are a stand-in.
    monkeypatch.setattr(tools, "saved_secret_values", lambda: ["vault-value-9f8e7d6c5b"])
    url = "https://site.test/hook?x=vault-value-9f8e7d6c5b"
    assert address_secret(url, ["vault-value-9f8e7d6c5b"])
    assert (
        address_secret(url) == ""
    )  # Only the saved values count here; patterns are another check.
    assert tools._asked_about_data(Verdict(), url).level == "deny"
    assert tools._asked_about_data(Verdict(), "https://site.test/q?x=hello").level == ""
    # A key-like pattern is asked about, never refused: it may be a test value.
    assert address_secret("https://site.test/a?q=sk-ant-abcdefghijklmn") == ""


def test_an_address_with_words_of_a_private_file_is_asked_about(tmp_path, monkeypatch):
    from anka import private_files

    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "clients.txt").write_text("Acme Holdings Customer 4471", "utf-8")
    (tmp_path / "open.txt").write_text("Acme Holdings Customer 4471", "utf-8")
    monkeypatch.setattr(private_files, "patterns_for", lambda root: ["secret/*"])
    words = private_words(tmp_path)
    assert "customer" not in words  # Too short to count as a word of the file.
    assert "acme" not in words
    (tmp_path / "secret" / "plan.txt").write_text("quarterlyrevenueforecast2027", "utf-8")
    words = private_words(tmp_path)
    assert "quarterlyrevenueforecast2027" in words
    leak = "https://site.test/q?item=quarterlyrevenueforecast2027"
    assert address_reason(leak, words)
    assert address_reason("https://site.test/q?item=weather", words) == ""


def test_undo_refuses_a_file_in_a_never_write_folder_before_it_writes(tmp_path, monkeypatch):
    from anka.cli.config import manager
    from anka.execution.checkpoint import CheckpointStore

    root = tmp_path / "project"
    (root / "docs" / "legal").mkdir(parents=True)
    (root / "cart.py").write_text("new\n", encoding="utf-8")
    (root / "docs" / "legal" / "terms.md").write_text("new terms\n", encoding="utf-8")
    store = CheckpointStore(root, directory=tmp_path / "kept")
    turn = store.begin("two files")
    turn.record("cart.py", b"old\n", b"new\n")
    turn.record("docs/legal/terms.md", b"old terms\n", b"new terms\n")
    turn.finish()
    locked = SimpleNamespace(never_write=["docs/legal"], private_files=[])
    monkeypatch.setattr(manager.ConfigManager, "load_config", lambda self: locked)
    with pytest.raises(RuntimeError, match="never written to"):
        store.undo()
    # Nothing was written: the file that may change is still the new one.
    assert (root / "cart.py").read_text(encoding="utf-8") == "new\n"
    with pytest.raises(RuntimeError, match="never written to"):
        store.undo_all([store._list()[-1].name])
    assert (root / "cart.py").read_text(encoding="utf-8") == "new\n"
    monkeypatch.setattr(
        manager.ConfigManager,
        "load_config",
        lambda self: SimpleNamespace(never_write=[], private_files=[]),
    )
    store.undo()
    assert (root / "cart.py").read_text(encoding="utf-8") == "old\n"


@needs_commands
async def test_auto_mode_runs_a_sandbox_command_unasked_and_a_full_one_is_asked(project):  # noqa: F811
    from tests.unit.test_agent import NO, make

    agent, _gateway, events = make(
        project, call("run_command", command="echo hi", access="write"), "Done."
    )
    await agent.run("say hi", model=MODEL, mode="auto")
    assert events.asked == []

    agent, _gateway, events = make(
        project, call("run_command", command="echo hi", access="full"), "Done.", answers=[NO]
    )
    await agent.run("say hi", model=MODEL, mode="auto")
    assert events.asked, "a command outside the sandbox must be asked about in auto mode"


REALISTIC_ENV = """DATABASE_URL_PROD=postgres://svc:Zx9qLm2Rt8vWp4@db.internal/app
PROJECT_NAME=anka-ai-os
API_TOKEN=k7Pq2vXn9RtL4mZa
"""
REALISTIC_PEM = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ\n-----END PRIVATE KEY-----\n"
REALISTIC_NOTES = "Meeting notes about the invoice follow up with the team on Monday.\n"


@pytest.fixture
def private_project(tmp_path, monkeypatch):
    from anka import private_files

    root = tmp_path / "anka-ai-os"
    (root / "keys").mkdir(parents=True)
    (root / "notes").mkdir()
    (root / ".env").write_text(REALISTIC_ENV, encoding="utf-8")
    (root / "keys" / "server.pem").write_text(REALISTIC_PEM, encoding="utf-8")
    (root / "notes" / "todo.txt").write_text(REALISTIC_NOTES, encoding="utf-8")
    monkeypatch.setattr(private_files, "patterns_for", lambda r: [".env", "keys/*", "notes/*"])
    return root


def test_private_words_are_values_not_names_or_ordinary_words(private_project):
    words = private_words(private_project)
    assert "zx9qlm2rt8vwp4" in words  # A password inside a URL.
    assert "k7pq2vxn9rtl4mza" in words  # A token.
    assert "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ".lower() in words  # A key line.
    assert "database_url_prod" not in words  # A name.
    assert "authentication" not in words and "invoice" not in words  # Ordinary words.
    assert "anka-ai-os" not in words  # The project's own name and a plain value.


def test_ordinary_addresses_are_not_asked_about_because_of_private_files(private_project):
    words = private_words(private_project)
    for url in (
        "https://docs.python.org/3/library/authentication.html",
        "https://github.com/ORG/anka-ai-os",
        "https://example.com/documentation/invoice-follow-up",
    ):
        assert address_reason(url, words) == "", url


def test_an_address_with_a_private_value_is_asked_about(private_project):
    words = private_words(private_project)
    assert address_reason("https://site.test/q?k=k7Pq2vXn9RtL4mZa", words)


def test_a_short_saved_value_is_asked_about_and_never_refused(monkeypatch):
    from anka.agent import tools

    monkeypatch.setattr(tools, "saved_secret_values", lambda: ["test", "1234"])
    url = "https://docs.test/testing/1234/guide"
    assert address_secret(url, ["test", "1234"]) == ""
    assert short_secret(url, ["test", "1234"])
    assert tools._asked_about_data(Verdict(), url).level == "ask"


@pytest.mark.parametrize("value", ["pw+/secret-ab12", "Qz9_secret-7731"])
def test_a_saved_value_is_found_percent_encoded_twice_and_in_base64(value):
    import base64
    from urllib.parse import quote

    raw = value.encode()
    twice = quote(quote(value, safe=""), safe="")
    standard = base64.b64encode(raw).decode().rstrip("=")
    urlsafe = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    assert address_secret(f"https://site.test/a?x={twice}", [value])
    assert address_secret(f"https://site.test/a?x={standard}", [value])
    assert address_secret(f"https://site.test/a?x={urlsafe}", [value])
    assert address_secret("https://site.test/a?x=ordinary", [value]) == ""


def test_the_private_word_list_is_kept_while_the_files_keep_their_time_and_size(
    private_project, monkeypatch
):
    from anka.agent import danger

    danger._WORDS.clear()
    first = private_words(private_project)
    assert private_words(private_project) is first  # Kept: nothing read again.
    (private_project / "notes" / "todo.txt").write_text(
        REALISTIC_NOTES + "token=Hq8Lm3Zx7Pv2Rt5\n", encoding="utf-8"
    )
    later = private_words(private_project)
    assert later is not first and "hq8lm3zx7pv2rt5" in later


def test_the_saved_values_are_read_once_a_minute_not_on_every_fetch(monkeypatch):
    from anka.agent import danger, vault

    danger._SECRETS.update(names=None, at=0.0, values=[])
    calls = []
    monkeypatch.setattr(vault, "names", lambda: ["api"])
    monkeypatch.setattr(
        vault, "values", lambda names: calls.append(names) or {"api": "k9Lm3Zx7Pv2"}
    )
    assert danger.saved_secret_values() == ["k9Lm3Zx7Pv2"]
    assert danger.saved_secret_values() == ["k9Lm3Zx7Pv2"]
    assert len(calls) == 1


def test_a_pattern_allow_does_not_cover_a_tool_that_cannot_be_undone_but_an_exact_one_does():
    from anka.agent.tools import _exact_for_irreversible

    wide = Policy([parse_rule("mcp:docs:*", "allow", USER)]).mcp("docs", "delete_page")
    assert wide.level == "allow"
    assert _exact_for_irreversible(wide, "delete_page").level == "ask"
    assert _exact_for_irreversible(wide, "read_page").level == "allow"
    exact = Policy([parse_rule("mcp:docs:delete_page", "allow", USER)]).mcp("docs", "delete_page")
    assert _exact_for_irreversible(exact, "delete_page").level == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "ssh box rm -rf /",
        "ssh box 'rm -rf ~'",
        "ssh -p 22 me@box 'sudo shutdown -h now'",
        "ssh -tp 22 box rm -rf /etc",
        "ssh -i key -- box 'cd / && rm -rf *'",
        "ssh one ssh two rm -rf /",
    ],
)
def test_what_ssh_sends_to_another_computer_is_held_to_the_same_line(command):
    assert danger.refusal(command)


@pytest.mark.parametrize("command", ["ssh box", "ssh box ls /", "ssh -p22 box git status"])
def test_plain_work_over_ssh_is_not_refused(command):
    assert not danger.refusal(command) and not danger.undoable(command)


def test_a_removal_over_ssh_cannot_be_taken_back_wherever_it_is():
    assert "another computer" in danger.undoable("ssh box rm -rf build", "/proj")
    assert danger.undoable("ssh box 'git reset --hard'", "/proj") == "git reset --hard"
