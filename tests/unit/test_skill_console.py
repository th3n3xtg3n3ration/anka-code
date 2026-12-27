# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Skills from work and from words, /skill remove, and /pin in the real console (skill_writer)."""

from pathlib import Path

import pytest

from anka.agent import skill_writer
from anka.agent.skills import find_skills
from anka.cli import skill_console
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.unit.test_console import console_shell  # noqa: F401

GOOD = """---
name: run-tests
description: Run the test suite of this project after a change.
---
# Run the tests

1. Run the suite:

```bash
pytest -q tests/unit/test_skill_console.py
```

2. Say what failed. Run `git status` first; $ git diff --stat shows the change.
"""
RAN = ["pytest -q tests/unit/test_skill_console.py", "git status", "git diff --stat"]


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


def problems(text, ran=RAN, taken=(), home=Path("/home/nobody-here")):
    return skill_writer.check(text, ran, set(taken), home)


def test_a_good_skill_passes_and_its_commands_may_be_listed_as_run():
    assert problems(GOOD) == []


def test_ordinary_everyday_commands_that_ran_are_never_refused():
    ran = [
        "git add -A",
        "for i in 1 2 3; do echo $i; done",
        "python -m pytest -q tests/unit/test_x.py",
        "ruff check --fix .",
        "cat $(git rev-parse --show-toplevel)/README.md",
        "ls -la",
        "npm test",
        "make check",
        "git diff HEAD~1 -- anka/cli",
        "python -c 'print(1)'",
    ]
    text = "---\nname: daily\ndescription: Everyday checks.\n---\n" + "\n".join(
        f"```bash\n{command}\n```" for command in ran
    )
    assert problems(text, ran=ran) == []


def test_a_command_that_did_not_run_is_refused_unless_marked_not_tried():
    text = GOOD + "\n```bash\nrm -rf build\n```\n"
    assert any("rm -rf build" in item for item in problems(text))
    marked = GOOD + "\n```bash\nrm -rf build  # not tried\n```\n"
    assert problems(marked) == []


def test_python_code_in_a_block_is_not_a_command():
    text = GOOD + "\n```python\nprint('never run here')\n```\n"
    assert problems(text) == []


@pytest.mark.parametrize(
    "text, word",
    [
        ("# no front matter\n", "front matter"),
        ("---\nname: x y\ndescription: d\n---\nbody\n", "name"),
        ("---\nname: ok\n---\nbody\n", "description"),
        ("---\nname: [broken\n---\nbody\n", "YAML"),
        ("---\nname: ok\ndescription: d\n---\n" + "line\n" * 90, "80 lines"),
        ("---\nname: ok\ndescription: d\n---\nuse ghp_" + "a" * 30 + "\n", "secret"),
        ("---\nname: ok\ndescription: d\n---\nwrite to jane@example.org\n", "e-mail"),
        ("---\nname: ok\ndescription: d\n---\nsee /Users/someone/work\n", "home folder"),
        ("---\nname: ok\ndescription: d\n---\nsee C:\\Users\\someone\\work\n", "home folder"),
    ],
)
def test_each_rule_refuses_its_kind_of_text(text, word):
    found = " ".join(problems(text))
    assert word in found


def test_a_name_that_exists_is_refused():
    assert any("exists" in item for item in problems(GOOD, taken={"run-tests"}))


def test_facts_come_from_the_conversation():
    messages = [
        AnkaMessage(role=MessageRole.USER, content="run the tests please"),
        AnkaMessage(
            role=MessageRole.ASSISTANT,
            content="",
            metadata={
                "tool_calls": [
                    {"name": "run_command", "arguments": {"command": "pytest -q"}},
                    {"name": "edit_file", "arguments": {"path": "a.py"}},
                ]
            },
        ),
    ]
    requests, commands, files = skill_writer.facts(messages)
    assert requests == ["run the tests please"]
    assert commands == ["pytest -q"] and files == ["a.py"]


def test_the_real_console_pins_and_unpins_the_conversation(console_shell):  # noqa: F811
    console_shell.run("/pin")
    manager = console_shell.agent.sessions
    current = manager.get_or_create_session().session_id
    assert manager.pinned_ids() == [current]
    console_shell.run("/pin off")
    assert manager.pinned_ids() == []


def test_the_real_console_removes_a_skill_into_the_trash_after_a_yes(console_shell, state):  # noqa: F811
    folder = state / "state" / "skills" / "old-deploy"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(GOOD.replace("run-tests", "old-deploy"), encoding="utf-8")
    asked = []

    async def yes(question):
        asked.append(question)
        return True

    console_shell._yes = yes
    console_shell.run("/skill remove old-deploy")
    assert asked and "trash" in asked[0]
    assert "old-deploy" not in find_skills(console_shell.root_path)
    trashed = list((state / "state" / "trash" / "skills").glob("old-deploy-*/SKILL.md"))
    assert len(trashed) == 1


def test_remove_without_a_yes_keeps_the_skill(console_shell, state):  # noqa: F811
    folder = state / "state" / "skills" / "keep-me"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(GOOD.replace("run-tests", "keep-me"), encoding="utf-8")

    async def no(question):
        return False

    console_shell._yes = no
    console_shell.run("/skill remove keep-me")
    assert (folder / "SKILL.md").is_file()


def test_the_real_console_writes_a_checked_skill_for_me(console_shell, state, monkeypatch):  # noqa: F811
    # The commands of the text must have run in this conversation: the first try does not.
    async def choose(title, options, selected=None, on_move=None):
        return "me"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    monkeypatch.setattr(skill_console, "make_ask", lambda gateway, model: _answer(GOOD))
    with pytest.raises(RuntimeError, match="did not pass the checks"):
        console_shell.run("/skill new run the tests")
    assert not (state / "state" / "skills" / "run-tests" / "SKILL.md").exists()
    for command in RAN:
        console_shell.agent.messages.append(
            AnkaMessage(
                role=MessageRole.ASSISTANT,
                content="",
                metadata={
                    "tool_calls": [{"name": "run_command", "arguments": {"command": command}}]
                },
            )
        )
    console_shell.run("/skill new run the tests")
    assert (state / "state" / "skills" / "run-tests" / "SKILL.md").is_file()


def _answer(text):
    async def ask(system, request):
        return text, 0.0

    return ask


def test_a_project_skill_the_user_keeps_is_not_asked_about_again(tmp_path):
    from anka.agent import trust

    root = tmp_path / "project"
    folder = root / ".anka" / "skills" / "run-tests"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(GOOD, encoding="utf-8")
    trust.approve_new(root, ".anka/skills/run-tests/SKILL.md")
    trust._decided.clear()
    trust._approved = None
    assert trust.question(root, earlier=lambda path, since: False) is None
