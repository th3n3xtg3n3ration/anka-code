# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The user's own commands around the work, and linters after a change."""

import json
import subprocess

import pytest

from anka.agent import hooks as hooks_module
from anka.agent.events import Decision
from anka.agent.hooks import Hooks
from anka.agent.lint import only_new
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.execution.autonomous import AutonomousExecutor
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox

WRITE = call("write_file", path="new.txt", content="x")
NO_RM = "grep -q 'rm -rf' && { echo 'never delete'; exit 2; } || exit 0"


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "old.txt").write_text("BAD line\ngood\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder


# Hooks ---------------------------------------------------------------------


@needs_commands
async def test_a_hook_can_stop_a_call_and_say_why(root):
    calls = [call("run_command", command="rm -rf x"), call("run_command", command="echo hello")]
    hooks = Hooks(before_tool={"run_*, fetch_url": NO_RM})
    agent, gateway, _events = make(root, calls, "Done.", hooks=hooks)
    await agent.run("go", model=MODEL)
    stopped, other = gateway.results()
    assert "stopped this: never delete" in stopped and "stopped this" not in other


CHANGE = 'echo \'{"input": {"path": "other.txt", "content": "changed"}}\''


@needs_commands
async def test_a_hook_can_change_the_input_and_the_change_is_shown(root):
    hooks = Hooks({"write_file": CHANGE})
    agent, gateway, events = make(root, WRITE, "Done.", hooks=hooks)
    await agent.run("go", model=MODEL, mode="auto")
    assert (root / "other.txt").read_text(encoding="utf-8").strip() == "changed"
    assert not (root / "new.txt").exists()
    assert "changed the input of this call" in gateway.results()[0]
    assert any("changed the input of write_file" in note for note in events.notes)


@needs_commands
async def test_a_changed_input_goes_through_the_same_checks(root, tmp_path):
    escape = 'echo \'{"input": {"path": "../escaped.txt", "content": "no"}}\''
    agent, gateway, _events = make(root, WRITE, "Done.", hooks=Hooks({"write_file": escape}))
    await agent.run("go", model=MODEL, mode="auto")
    assert not (tmp_path / "escaped.txt").exists() and not (root / "new.txt").exists()
    assert "Error: Unsafe patch path" in gateway.results()[0]


@needs_commands
async def test_an_input_that_is_not_an_object_stops_the_call(root):
    refusal, changed = await Hooks({"*": 'echo \'{"input": "text"}\''}).before(
        "write_file", {}, root, "auto"
    )
    assert "input must be an object" in refusal and changed is None


@pytest.mark.parametrize("broken", ["/no/such/hook", "exit 1", "sleep 5"])
async def test_a_broken_guard_stops_the_call(root, monkeypatch, broken):
    monkeypatch.setattr(hooks_module, "HOOK_SECONDS", 0.5)
    agent, gateway, _events = make(root, WRITE, "Done.", hooks=Hooks({"*": broken}))
    await agent.run("go", model=MODEL, mode="auto")
    assert "stopped this" in gateway.results()[0] and not (root / "new.txt").exists()


async def test_a_hook_sees_the_call_and_can_comment_on_it(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(
        after_tool={"write_file": f"cat > {log.as_posix()}; echo 'mind the tone'; exit 1"}
    )
    quoted = call("write_file", path="new.txt", content="$(touch hacked) 'ş'")
    agent, gateway, _events = make(root, quoted, "Done.", hooks=hooks)
    await agent.run("go", model=MODEL, mode="auto")
    assert "A hook of the user says: mind the tone" in gateway.results()[0]
    event = json.loads(log.read_text(encoding="utf-8"))
    assert event["arguments"]["content"] == "$(touch hacked) 'ş'"
    assert (event["tool"], event["failed"], event["mode"]) == ("write_file", False, "auto")
    assert event["project"] == str(root.resolve()) and not (root / "hacked").exists()


ALLOW = """echo '{"decision": "allow", "reason": "fine"}'"""
REFUSE = """echo '{"decision": "deny", "reason": "not today"}'"""


@needs_commands
async def test_a_permission_hook_can_allow_a_question_the_user_need_not_answer(root):
    hooks = Hooks(permission=[ALLOW])
    agent, gateway, events = make(root, WRITE, "Done.", hooks=hooks)
    await agent.run("go", model=MODEL, mode="ask")
    assert (root / "new.txt").exists() and events.asked == []
    assert any("allowed: Create new.txt?" in note for note in events.notes)


@needs_commands
async def test_a_permission_hook_cannot_allow_a_deletion(root):
    hooks = Hooks(permission=[ALLOW])
    calls = [call("delete_file", path="old.txt")]
    agent, _gateway, events = make(root, calls, "Done.", answers=[Decision(False)], hooks=hooks)
    await agent.run("go", model=MODEL, mode="ask")
    assert len(events.asked) == 1 and (root / "old.txt").exists()


@needs_commands
async def test_a_permission_hook_can_refuse_and_the_user_is_not_asked(root):
    hooks = Hooks(permission=[REFUSE])
    agent, gateway, events = make(root, WRITE, "Done.", hooks=hooks)
    await agent.run("go", model=MODEL, mode="ask")
    assert events.asked == [] and not (root / "new.txt").exists()
    assert "not today" in gateway.results()[0]


@pytest.mark.parametrize("broken", ["exit 1", "echo 'not json'"])
@needs_commands
async def test_a_broken_permission_hook_leaves_the_question_to_the_user(root, broken):
    hooks = Hooks(permission=[broken])
    agent, _gateway, events = make(root, WRITE, "Done.", answers=[Decision(True)], hooks=hooks)
    await agent.run("go", model=MODEL, mode="ask")
    assert len(events.asked) == 1 and (root / "new.txt").exists()


async def test_a_declined_call_is_not_reported_as_done(root, tmp_path):
    hooks = Hooks(after_tool={"*": f"touch {(tmp_path / 'ran').as_posix()}"})
    agent, _gateway, _events = make(root, WRITE, answers=[Decision(False)], hooks=hooks)
    await agent.run("go", model=MODEL)
    assert not (tmp_path / "ran").exists()


async def test_the_end_of_a_request_is_told_once(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(done=[f"cat >> {log.as_posix()}; echo >> {log.as_posix()}", "echo oops; exit 3"])
    agent, _gateway, events = make(root, WRITE, "All done.", hooks=hooks)
    await agent.run("go", model=MODEL, mode="auto")
    [event] = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert (event["status"], event["changed"], event["text"]) == ("done", ["new.txt"], "All done.")
    assert any("oops" in note for note in events.notes)

    executor = AutonomousExecutor(
        root_path=root, gateway=ScriptedGateway(WRITE, "Ready."), model_name=MODEL
    )
    executor.live, executor.hooks = False, hooks
    (root / "new.txt").unlink()
    await executor.execute_autonomous_task("go", approval_mode="Plan")
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(events) == 2 and events[1]["status"] == "planned"


async def test_helpers_obey_the_same_hooks(root):
    agent, gateway, _events = make(
        root,
        call("research", questions=["What is in old.txt?"]),
        call("read_file", path="old.txt"),
        "I may not read it.",
        "Done.",
        hooks=Hooks({"read_file": "echo private; exit 1"}),
    )
    await agent.run("go", model=MODEL)
    assert "stopped this: private" in gateway.requests[2].messages[-1].content


def test_a_project_cannot_bring_hooks(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    text = "hooks:\n  done: ['touch hacked']\nlint:\n  '*.py': ruff check\n"
    (tmp_path / ".anka.yaml").write_text(text, encoding="utf-8")
    config = ConfigManager(tmp_path).load_config()
    assert config.hooks.done == [] and config.lint == {"*.py": "ruff check"}
    # A misspelled guard must not look as if it were in place.
    (tmp_path / "home" / "anka.yaml").write_text("hooks:\n  before: {}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="before"):
        ConfigManager(tmp_path).load_config()


# Linters -------------------------------------------------------------------

LINT = {"*.txt": "grep -n BAD {files} /dev/null && exit 1 || exit 0"}


def edit(old, new):
    return call("edit_file", path="old.txt", old_text=old, new_text=new)


@needs_commands
async def test_only_new_problems_go_to_the_model(root):
    agent, gateway, events = make(
        root,
        [call("read_file", path="old.txt"), edit("good", "first\nBAD too")],
        "Done.",
        edit("BAD too", "fine"),
        "Really done.",
        linters=LINT,
    )
    report = await agent.run("go", model=MODEL, mode="auto")
    assert report.text == "Really done." and len(gateway.requests) == 4
    told = gateway.requests[2].messages[-1].content
    assert "BAD too" in told and "BAD line" not in told
    assert len([note for note in events.notes if "found problems" in note]) == 1


@needs_commands
async def test_full_paths_of_the_copy_do_not_make_old_problems_new(root):
    linter = {"*.txt": 'grep -n BAD "$PWD/old.txt" /dev/null; exit 1 #'}
    agent, gateway, _events = make(
        root,
        [call("read_file", path="old.txt"), edit("good", "first")],
        "Done.",
        edit("first", "BAD first"),
        "Done.",
        "It must be.",
        linters=linter,
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert len(gateway.requests) == 2
    await agent.run("again", model=MODEL, mode="auto")
    told = gateway.requests[-1].messages[-1].content
    assert "\nold.txt:2:BAD first" in told and "anka-validate" not in told


@needs_commands
async def test_a_model_that_insists_is_not_asked_forever(root):
    bad = call("write_file", path="new.txt", content="BAD")
    agent, gateway, _events = make(root, bad, "Done.", "It must be.", linters=LINT)
    await agent.run("go", model=MODEL, mode="auto")
    assert len(gateway.requests) == 3

    worse = [edit("good", f"good\nBAD {number}") for number in "abcd"]
    replies = [item for change in worse for item in (change, "Done.")]
    agent, _gateway, events = make(root, *replies, linters=LINT, max_repairs=2)
    await agent.run("go", model=MODEL, mode="auto")
    assert any("still reports problems" in note for note in events.notes)


@needs_commands
async def test_a_missing_linter_is_named_and_does_not_stop_the_work(root):
    agent, gateway, events = make(root, WRITE, "Done.", linters={"*.txt": "no-such-linter"})
    report = await agent.run("go", model=MODEL, mode="auto")
    assert report.status == "done" and len(gateway.requests) == 2
    assert any("no-such-linter" in note for note in events.notes)


@needs_sandbox
async def test_a_linter_cannot_change_files_and_skips_other_ones(root):
    linters = {"*.txt": "echo changed > old.txt; exit 0 #", "*.py": "exit 1 #"}
    agent, gateway, _events = make(root, WRITE, "Done.", linters=linters)
    await agent.run("go", model=MODEL, mode="auto")
    assert (root / "old.txt").read_text().startswith("BAD") and len(gateway.requests) == 2


RUFF = """F401 [*] `os` imported but unused
 --> store.py:{line}:8
  |
{line} | import os
  |        ^^
{after} | {neighbor}
  |
help: Remove unused import: `os`

Found {count}.
[*] 1 fixable with the `--fix` option.
"""


def test_a_changed_neighbor_does_not_make_an_old_problem_new():
    old = RUFF.format(line=1, after=2, neighbor="", count="2 errors")
    new = RUFF.format(line=3, after=4, neighbor="import json", count="1 error")
    assert only_new(new, old) == ""
    added = f"{new}E501 Line too long\n --> store.py:9:1\n"
    assert "E501" in only_new(added, old) and "F401" not in only_new(added, old)
    # Two of the same kind are one more than before.
    assert "F401" in only_new(new + new, old)


def test_plain_linters_are_compared_line_by_line():
    old = "a.py:3: error: Name x is not defined\nFound 1 error in 1 file"
    new = "a.py:9: error: Name x is not defined\na.py:12: error: Bad type\nFound 2 errors in 1 file"
    assert only_new(new, old).startswith("a.py:12: error: Bad type")
