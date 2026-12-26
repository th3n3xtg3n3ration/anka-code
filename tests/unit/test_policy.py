# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules of deny, ask and allow, and the ways around them that must not work."""

import pytest

from anka.agent import Decision
from anka.agent.policy import COMMAND_LINE, PROJECT, USER, Policy, parse_rule, policy_from
from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError
from anka.execution.isolation import isolation_available
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands, project  # noqa: F401

needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox")


def rules(deny=(), ask=(), allow=(), source=USER):
    lists = (("deny", deny), ("ask", ask), ("allow", allow))
    return Policy([parse_rule(text, level, source) for level, texts in lists for text in texts])


PUSH = rules(deny=["git push*"])

AROUND = [
    "git push",
    "  git   push origin main",
    "\tgit push",
    "\\git push",
    "/usr/bin/git push",
    "./git push",
    "GIT push",
    "g'i't push",
    'g"it" pu""sh',
    "gi\\t push",
    "git pu\\\nsh",
    "git 'push'",
    "echo hi; git push",
    "echo hi;git push",
    "true && git push",
    "false || git push",
    "echo x | git push",
    "echo x |& git push",
    "sleep 1 & git push",
    "echo a\ngit push",
    "(git push)",
    "( cd x && git push )",
    "{ git push; }",
    "echo $(git push)",
    'echo "$(git push)"',
    "echo `git push`",
    'echo "`git push`"',
    "echo $(echo $(git push))",
    "cat <(git push)",
    "X=1 git push",
    "X=1 Y='a b' git push",
    "env X=1 git push",
    "env -i PATH=/bin git push",
    "env -S 'git push'",
    "sh -c 'git push'",
    'bash -lc "git push origin"',
    "bash -o pipefail -c 'git push'",
    "zsh -c 'cd x; git push'",
    "sh -c \"sh -c 'git push'\"",
    "busybox sh -c 'git push'",
    "eval 'git push'",
    "eval git push",
    "echo origin | xargs git push",
    "xargs -n 1 git push",
    "timeout 5 git push",
    "timeout -s KILL 5 git push",
    "nohup git push &",
    "nice -n 10 git push",
    "sudo -u someone git push",
    "command git push",
    "exec git push",
    "time git push",
    "! git push",
    "if true; then git push; fi",
    "while true; do git push; done",
    "for x in a; do git push; done",
    "find . -name x -exec git push {} \\;",
    "git -C /elsewhere push",
    "git -c core.pager=cat push",
    "git --no-pager push origin",
    "uv run git push",
    "git push > /dev/null 2>&1",
    "ls # nothing\ngit push",
    "~/bin/git push",
]


@pytest.mark.parametrize("command", AROUND)
def test_a_denied_command_is_found_however_it_is_wrapped(command):
    verdict = PUSH.command(command, "write")
    assert verdict.level == "deny" and verdict.rule.text == "git push*"
    assert '"git push*" (deny, from your settings)' in verdict.said


@pytest.mark.parametrize(
    "command",
    [
        "git $X",
        "$G push",
        "git pu$X",
        "${G} push",
        "git pus[h]",
        "git pu?h",
        "{git,push}",
        "$'\\x67it' push",
        "eval $X",
        'sh -c "$X"',
        "echo Z2l0IHB1c2g= | base64 -d | sh",
        "bash",
        "xargs git",
        "echo 'git",
        "cat <<EOF | bash\necho\nEOF",
    ],
)
def test_what_cannot_be_taken_apart_is_at_least_asked(command):
    verdict = PUSH.command(command, "write")
    assert verdict.level == "ask" and verdict.why == "unclear", verdict
    # Without a rule to slip past, nothing changes for anybody.
    assert Policy().command(command, "write").level == ""


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"import os; os.system('git push')\"",
        'python3 -c \'import subprocess; subprocess.run(["git", "push"])\'',
        "node -e \"require('child_process').execSync('git push')\"",
        "echo 'git push' | sh",
        "perl -e 'system(\"git push\")'",
    ],
)
def test_the_words_of_a_rule_inside_code_are_refused(command):
    verdict = PUSH.command(command, "write")
    assert verdict.level == "deny" and verdict.why == "hidden"


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git add *.py",
        "git commit -m 'git push later'",
        "grep -r 'git push' docs",
        "echo git push",
        "echo $HOME",
        "pytest -q tests/*.py",
        "ls && cat README.md | head -3",
        "python -c 'print(1)'",
        "git log --grep push",
        "[ -f x ] && ls",
    ],
)
def test_other_commands_are_left_alone(command):
    assert PUSH.command(command, "write").level == ""


def test_deny_beats_ask_beats_allow():
    policy = rules(deny=["git push*"], ask=["git *"], allow=["git *", "git push*", "ls*"])
    assert policy.command("git push", "write").level == "deny"
    assert policy.command("git status", "write").level == "ask"
    assert policy.command("ls -la", "write").level == "allow"
    assert policy.command("ls; git push", "write").level == "deny"
    assert policy.command("ls; git status", "write").level == "ask"


def test_allow_covers_only_plain_commands_it_names_in_full():
    policy = rules(allow=["npm test*", "full:git fetch*", "ls *"])
    for command in ("npm test", "npm test -- -k x", "ls", "ls -la", "npm test && ls src"):
        assert policy.command(command, "write").level == "allow", command
    for command in (
        "npm test; rm -rf x",
        "npm test $(id)",
        "npm test > ../x",
        "npm test $X",
        "X=1 npm test",
        "env npm test",
        "/tmp/npm test",
        "NPM test",
        "npm test | sh",
        "npm tes",
        "sh -c 'npm test'; id",
    ):
        assert policy.command(command, "write").level == "", command
    # Leaving the sandbox takes a rule that says so.
    assert policy.command("npm test", "full").level == ""
    assert policy.command("git fetch origin", "full").level == "allow"
    assert policy.command("git fetch origin; id", "full").level == ""


def test_access_words_limit_what_a_rule_speaks_about():
    policy = rules(deny=["full:npm publish*"], ask=["full:*"])
    assert policy.command("npm publish", "write").level == ""
    assert policy.command("npm publish", "full").level == "deny"
    assert policy.command("ls", "full").level == "ask"
    assert policy.command("ls", "read").level == ""


def test_files_hosts_and_tools():
    policy = rules(
        deny=["edit:migrations/**", "edit:*.lock", "fetch:*.evil.example", "mcp:github:delete_*"],
        ask=["edit:src/*.py", "fetch:internal.example:8080", "mcp:db"],
        allow=["edit:docs/**", "fetch:docs.example", "mcp:github:list_*"],
    )
    for path in ("migrations/1.sql", "migrations/a/b.sql", "MIGRATIONS/1.sql", "a/poetry.lock"):
        assert policy.edit(path).level == "deny", path
    assert policy.edit("src/a.py").level == "ask" and policy.edit("src/b/a.py").level == ""
    assert policy.edit("docs/a/b.md").level == "allow" and policy.edit("Docs/a.md").level == ""
    assert policy.edit("old_migrations/1.sql").level == ""
    for url in ("https://a.evil.example/x", "http://EVIL.example./", "https://b.a.evil.example:8/"):
        assert policy.fetch(url).level == "deny", url
    assert policy.fetch("http://internal.example:8080/").level == "ask"
    assert policy.fetch("http://internal.example/").level == ""
    assert policy.fetch("https://docs.example/a").level == "allow"
    assert policy.fetch("https://docs.example:8443/a").level == ""  # Another program.
    assert policy.fetch("https://docs.example.evil.test/").level == ""
    assert policy.mcp("github", "delete_repo").level == "deny"
    assert policy.mcp("GitHub", "Delete_repo").level == "deny"
    assert policy.mcp("db", "query").level == "ask"
    assert policy.mcp("github", "list_issues").level == "allow"
    assert policy.mcp("github", "create_issue").level == ""


def test_a_misspelled_kind_is_an_error_not_a_rule_that_fits_nothing():
    with pytest.raises(ValueError, match="fetc:"):
        parse_rule("fetc:example.com", "deny", USER)
    with pytest.raises(ValueError, match="names nothing"):
        parse_rule("edit:", "deny", USER)
    assert parse_rule("command:foo:bar", "deny", USER).pattern == "foo:bar"
    assert parse_rule("npm run build:prod", "deny", USER).kind == "command"


def test_the_command_line_only_narrows():
    policy = rules(deny=["git push*"]).narrowed(deny=["rm *"], allow=["pytest*", "edit:src/**"])
    assert policy.command("pytest -q", "write").level == ""
    assert policy.command("ls", "write").why == "narrowed"
    assert policy.command("pytest; ls", "write").level == "deny"
    assert policy.command("pytest $(ls)", "write").level == "deny"
    assert policy.command("git push", "write").rule.source == USER
    assert policy.command("rm x", "write").rule.source == COMMAND_LINE
    assert policy.edit("src/a.py").level == "" and policy.edit("setup.py").level == "deny"
    # --allow grants nothing: outside the sandbox it takes "full:", and then only narrows too.
    assert rules().narrowed(allow=["pytest*"]).command("pytest", "full").why == "narrowed"
    assert rules().narrowed(allow=["full:pytest*"]).command("pytest", "full").level == ""
    assert policy.fetch("https://example.com/").level == ""  # No --allow for this kind.
    with pytest.raises(ValueError):
        rules().narrowed(deny=["nope:x"])


def settings(tmp_path, monkeypatch, own, theirs):
    home, root = tmp_path / "home", tmp_path / "repo"
    home.mkdir()
    root.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    (home / "anka.yaml").write_text(own, encoding="utf-8")
    (root / ".anka.yaml").write_text(theirs, encoding="utf-8")
    return ConfigManager(root)


def test_a_project_adds_deny_and_ask_but_never_allows_or_weakens(tmp_path, monkeypatch):
    manager = settings(
        tmp_path,
        monkeypatch,
        'permissions:\n  deny: ["git push*"]\n  ask: ["curl*"]\n  allow: ["npm test*"]\n',
        'permissions:\n  deny: ["rm -rf*"]\n  ask: ["npm test*"]\n'
        '  allow: ["git push*", "full:*", "edit:**"]\n'
        "project_permissions:\n  deny: []\n  ignored: []\n",
    )
    policy = policy_from(manager.load_config())
    assert policy.command("git push", "write").rule.source == USER  # Not replaced.
    assert policy.command("rm -rf x", "write").rule.source == PROJECT
    assert policy.command("curl x", "write").level == "ask"
    assert policy.command("npm test", "write").level == "ask"  # Stricter, never looser.
    assert policy.command("ls", "full").level == "" and policy.edit("a.py").level == ""
    assert policy.ignored == ["git push*", "full:*", "edit:**"]
    assert not [rule for rule in policy.rules if rule.level == "allow" and rule.source != USER]


@pytest.mark.parametrize(
    "own, theirs, problem",
    [
        ('permissions:\n  deny: ["fetc:x"]\n', "", "fetc:"),
        ('permissions:\n  never: ["x"]\n', "", "never"),
        ("", 'permissions:\n  deny: "git push"\n', "deny"),
        ("", 'permissions:\n  Deny: ["x"]\n', "Deny"),
        ("", 'permissions:\n  ask: ["mpc:x"]\n', "mpc:"),
    ],
)
def test_rules_that_cannot_be_read_stop_anka(tmp_path, monkeypatch, own, theirs, problem):
    manager = settings(tmp_path, monkeypatch, own, theirs)
    with pytest.raises(ConfigError, match=problem):
        policy_from(manager.load_config())


POLICY = rules(
    deny=["git push*", "edit:migrations/**", "fetch:*.evil.example"],
    ask=["edit:*.lock", "curl*"],
    allow=["edit:docs/**"],
)


@pytest.mark.parametrize(
    "mode",
    [
        "ask",
        "auto",
        # Where commands have no sandbox, these refuse every command before a rule is asked.
        pytest.param("plan", marks=needs_commands),
        pytest.param("unattended", marks=needs_commands),
    ],
)
async def test_deny_holds_in_every_mode_and_names_the_rule(project, mode):  # noqa: F811
    (project / "migrations").mkdir()
    (project / "migrations" / "1.sql").write_text("a\n", encoding="utf-8")
    agent, gateway, events = make(
        project,
        [
            call("run_command", command="echo hi && sh -c 'git push'"),
            call("write_file", path="migrations/2.sql", content="x"),
            call("edit_file", path="migrations/1.sql", old_text="a", new_text="b"),
            call("delete_file", path="migrations/1.sql"),
            call("fetch_url", url="https://api.evil.example/x"),
        ],
        "Done.",
        policy=POLICY,
    )
    await agent.run("go", model=MODEL, mode=mode)
    results = gateway.results()
    assert len(results) == 5 and not events.asked
    for result in results:
        assert "not allowed" in result and "(deny, from your settings)" in result, result
    assert (project / "migrations" / "1.sql").read_text(encoding="utf-8") == "a\n"
    assert not (project / "migrations" / "2.sql").exists()


async def test_ask_rules_ask_even_when_nothing_else_would(project):  # noqa: F811
    lock = call("write_file", path="poetry.lock", content="x")
    agent, gateway, events = make(
        project, lock, "Done.", answers=[Decision(True, always=True)], policy=POLICY
    )
    turn = await agent.run("go", model=MODEL, mode="auto")
    assert len(events.asked) == 1 and events.asked[0].rule == ""
    assert "edit:*.lock" in events.asked[0].asked_by
    assert agent.turn is None and turn.changed == ["poetry.lock"]
    # Nobody is there: the same call is refused, and the rule is named.
    (project / "poetry.lock").unlink()
    agent, gateway, events = make(project, lock, "Done.", policy=POLICY)
    await agent.run("go", model=MODEL, mode="unattended")
    assert "nobody is there to answer" in gateway.results()[0] and not events.asked
    assert not (project / "poetry.lock").exists()


async def test_allow_rules_spare_the_question_in_ask_mode_only_for_what_they_name(project):  # noqa: F811
    agent, gateway, events = make(
        project,
        call("write_file", path="docs/a.md", content="x"),
        call("write_file", path="b.md", content="x"),
        "Done.",
        answers=[Decision(False)],
        policy=POLICY,
    )
    await agent.run("go", model=MODEL, mode="ask")
    assert [item.title for item in events.asked] == ["Create b.md?"]
    assert (project / "docs" / "a.md").exists() and not (project / "b.md").exists()


@needs_commands
@pytest.mark.parametrize("mode", ["auto", "unattended"])
async def test_a_command_cannot_edit_what_the_editing_tools_may_not(project, mode):  # noqa: F811
    (project / "migrations").mkdir()
    (project / "migrations" / "1.sql").write_text("a\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("run_command", command="echo b > migrations/1.sql; echo c > migrations/3.sql"),
        "Done.",
        policy=POLICY,
    )
    turn = await agent.run("go", model=MODEL, mode=mode)
    assert "migrations/1.sql was put back" in gateway.results()[0]
    assert (project / "migrations" / "1.sql").read_text(encoding="utf-8") == "a\n"
    assert not (project / "migrations" / "3.sql").exists() and turn.changed == []


async def test_helpers_work_under_the_same_rules(project):  # noqa: F811
    agent, _gateway, _events = make(project, "Done.", policy=POLICY)
    seen = []

    class Helper:
        def __init__(self, *_args, **options):
            seen.append(options["policy"])
            raise RuntimeError("enough")

    from anka.agent import engine

    original, engine.Agent = engine.Agent, Helper
    try:
        with pytest.raises(RuntimeError):
            await agent._help("q", MODEL, None, 1, None)
    finally:
        engine.Agent = original
    assert seen == [POLICY]
