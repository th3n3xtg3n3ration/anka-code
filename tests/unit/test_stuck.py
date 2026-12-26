# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""When the model is stuck: the same call failing, or two calls taking turns."""

from anka.agent.stuck import StuckWatch
from tests.scripted import call
from tests.unit.test_agent import make
from tests.unit.test_subagents import DELEGATE


def named(name, **arguments):
    """A call as the engine keeps it: a name and its arguments."""
    return {"name": name, "arguments": arguments}


MISSING = named("read_file", path="missing.txt")
LIST, READ = named("list_files"), named("read_file", path="cart.py")
HEALTH = named("run_command", command="curl -s localhost:8000/health")
# The same calls as the scripted model replies with them.
MISSING_REPLY = call("read_file", path="missing.txt")
LIST_REPLY, READ_REPLY = call("list_files"), call("read_file", path="cart.py")


def failing(watch, item, text, revision=0):
    return watch.add(item, text, True, revision)


def test_the_same_failure_text_three_times_is_stuck():
    watch = StuckWatch()
    assert [failing(watch, MISSING, "not found") for _ in range(2)] == [False, False]
    assert failing(watch, MISSING, "not found") is True


def test_failure_text_that_differs_only_in_numbers_is_the_same():
    watch = StuckWatch()
    texts = ["refused at 12:01 pid 4411", "refused at 12:02 pid 4512", "refused at 12:03 pid 4613"]
    assert [failing(watch, HEALTH, text) for text in texts] == [False, False, True]


def test_changing_failure_text_is_only_stuck_at_six():
    watch = StuckWatch()
    texts = [f"error {word}" for word in ("one", "two", "three", "four", "five")]
    assert not any(failing(watch, MISSING, text) for text in texts)
    assert failing(watch, MISSING, "error six") is True


def test_a_change_to_the_project_starts_the_count_again():
    watch = StuckWatch()
    results = [failing(watch, MISSING, "not found", revision) for revision in range(5)]
    assert results == [False] * 5  # Each try came after a change.


def test_a_different_call_or_a_success_does_not_count_as_failing():
    watch = StuckWatch()
    assert not any(failing(watch, named("read_file", path=f"{n}.txt"), "x") for n in range(5))
    assert not any(watch.add(MISSING, "not found", False, 0) for _ in range(5))


def test_two_calls_taking_turns_with_the_same_results_are_stuck():
    watch = StuckWatch()
    turns = [LIST, READ] * 3
    results = [watch.add(item, "same", False, 7) for item in turns]
    assert results == [False] * 5 + [True]


def test_taking_turns_with_changing_results_is_not_stuck():
    watch = StuckWatch()
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    turns = [(LIST, words[n // 2]) if n % 2 == 0 else (READ, "x") for n in range(12)]
    results = [watch.add(item, text, False, 7) for item, text in turns]
    assert not any(results)


def test_taking_turns_where_only_numbers_change_is_stuck():
    watch = StuckWatch()
    results = []
    for n in range(3):
        results.append(watch.add(HEALTH, f"starting {n}", False, 0))
        results.append(watch.add(LIST, "same", False, 0))
    assert results[:-1] == [False] * 5
    assert results[-1] is True


def test_program_tools_never_count_by_themselves():
    watch = StuckWatch()
    program = named("read_program", id="p1")
    results = [failing(watch, program, "not running") for _ in range(10)]
    results += [watch.add(item, "same", False, 0) for item in [program, LIST] * 4]
    assert not any(results)


def test_taking_turns_with_a_change_between_is_fine():
    watch = StuckWatch()
    results = []
    for revision in range(3):
        results.append(watch.add(LIST, "same", False, revision))
        results.append(watch.add(READ, "same", False, revision))
    assert not any(results)


def test_the_same_test_run_after_each_edit_is_not_repetition():
    watch = StuckWatch()
    tests = named("run_command", command="pytest -q")
    assert not any(failing(watch, tests, "1 failed", revision) for revision in range(6))


async def test_the_third_failure_gets_a_note_and_the_next_one_stops(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    agent, gateway, events = make(project, *[MISSING_REPLY] * 4, "never reached")
    report = await agent.run("read it", model="scripted")
    assert report.status == "stopped"
    assert len(gateway.requests) == 4  # The note came after the third; the fourth stops.
    note = gateway.requests[3].messages[-1].content
    assert "read_file" in note and "missing.txt" in note and "3 times" in note
    assert "read_file" in note and "search" in note and "write_file" in note
    assert any("keeps making the same call" in text for text in events.notes)


async def test_a_different_call_that_works_clears_the_stuck_state(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    replies = [MISSING_REPLY] * 3 + [LIST_REPLY, MISSING_REPLY, "Done."]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("read it", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "Done.")
    # The fourth failure is a new stuck state after the working call: a note, not a stop.
    assert "failed the same way 4 times" in gateway.requests[-1].messages[-1].content
    assert len(gateway.requests) == 6


async def test_repeating_the_same_working_call_gets_a_note_then_a_stop(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    agent, gateway, _events = make(project, *[LIST_REPLY] * 7, "never reached")
    report = await agent.run("look", model="scripted", mode="auto")
    assert report.status == "stopped"
    assert len(gateway.requests) == 6  # The fifth same result gets the note, the sixth stops.
    assert "gave the same result 5 times" in gateway.requests[5].messages[-1].content


async def test_the_loop_stops_when_two_calls_take_turns(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "cart.py").write_text("x = 1\n", encoding="utf-8")
    replies = [LIST_REPLY, READ_REPLY] * 3 + [LIST_REPLY, "never reached"]
    agent, gateway, events = make(project, *replies)
    report = await agent.run("look", model="scripted", mode="auto")
    assert report.status == "stopped"
    assert len(gateway.requests) == 7  # The sixth call gets a note; the seventh stops.
    assert "took turns" in gateway.requests[6].messages[-1].content
    assert any("keeps making the same call" in note for note in events.notes)


async def test_edits_between_failing_tries_do_not_stop_the_loop(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    steps = []
    for number in range(1, 4):  # Fail, change the project, then try the same read again.
        steps += [MISSING_REPLY, call("write_file", path="a.txt", content=str(number))]
    agent, _gateway, _events = make(project, *steps, "Done.")
    report = await agent.run("read it", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "Done.")


async def test_a_sed_fix_by_a_command_counts_as_a_change(tmp_path):
    from anka.execution.isolation import commands_isolated

    if not commands_isolated():
        import pytest

        pytest.skip("no sandbox")
    project = tmp_path / "project"
    project.mkdir()
    (project / "m.py").write_text("VALUE = 1\n", encoding="utf-8")
    check = call("run_command", command="grep -q 'VALUE = 2' m.py")
    fix = call("run_command", command="sed -i.bak 's/VALUE = 1/VALUE = 2/' m.py")
    # The same check fails, a command edits the file, and the same check fails again.
    replies = [check, fix, check, fix, check, fix, check, "Done.", "Looks right."]
    agent, _gateway, _events = make(project, *replies)
    report = await agent.run("fix it", model="scripted", mode="auto")
    assert report.status == "done"


def test_a_request_gets_only_a_few_notes_whatever_works_in_between():
    watch, given = StuckWatch(), 0
    for _ in range(6):
        while not failing(watch, MISSING, "not found"):
            pass
        given += watch.first_time()
        watch.add(LIST, "a.py", False, 0)
    assert given == 3


async def test_a_sub_agent_that_is_stuck_gets_the_note_and_then_stops(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    # The parent delegates; the sub-agent repeats a failing read: a note after three, a stop at four.
    agent, gateway, _events = make(project, DELEGATE, *[MISSING_REPLY] * 4, "final")
    report = await agent.run("look", model="scripted")
    assert report.status == "done"
    [item] = agent.subagents.items
    assert item.status == "stopped"
    # Requests: the parent's, then the sub-agent's four; the fifth one carries the note.
    note = gateway.requests[4].messages[-1].content
    assert "read_file" in note and "failed the same way 3 times" in note
