"""When the model is stuck: the same call failing, or two calls taking turns."""

from anka.agent.stuck import StuckWatch
from tests.scripted import call
from tests.unit.test_agent import make


def named(name, **arguments):
    """A call as the engine keeps it: a name and its arguments."""
    return {"name": name, "arguments": arguments}


MISSING = named("read_file", path="missing.txt")
LIST, READ = named("list_files"), named("read_file", path="cart.py")
# The same calls as the scripted model replies with them.
MISSING_REPLY = call("read_file", path="missing.txt")
LIST_REPLY, READ_REPLY = call("list_files"), call("read_file", path="cart.py")


def test_the_same_call_failing_three_times_is_stuck_whatever_the_text():
    watch = StuckWatch()
    assert [watch.add(MISSING, True, 0) for _ in range(2)] == [False, False]
    assert watch.add(MISSING, True, 0) is True


def test_a_change_to_the_project_starts_the_count_again():
    watch = StuckWatch()
    results = [watch.add(MISSING, True, revision) for revision in (0, 1, 2, 3, 4)]
    assert results == [False] * 5  # Each try came after a change, so none repeats the last.


def test_a_different_call_or_a_success_does_not_count_as_failing():
    watch = StuckWatch()
    assert not any(watch.add(named("read_file", path=f"{n}.txt"), True, 0) for n in range(5))
    assert not any(watch.add(MISSING, False, 0) for _ in range(2))  # Two tries, then one more.


def test_two_calls_taking_turns_with_nothing_changed_are_stuck():
    watch = StuckWatch()
    turns = [LIST, READ] * 3
    results = [watch.add(item, False, 7) for item in turns]
    assert results == [False] * 5 + [True]


def test_taking_turns_with_a_change_between_is_fine():
    watch = StuckWatch()
    results = [watch.add(LIST, False, 0), watch.add(READ, False, 0)]
    results += [watch.add(LIST, False, 1), watch.add(READ, False, 1)]
    results += [watch.add(LIST, False, 2), watch.add(READ, False, 2)]
    assert not any(results)


def test_the_same_test_run_after_each_edit_is_not_repetition():
    watch = StuckWatch()
    tests = named("run_command", command="pytest -q")
    results = []
    for revision in range(6):
        results.append(watch.add(tests, True, revision))  # Failing each time, after an edit.
    assert not any(results)


async def test_the_loop_stops_at_the_third_failure_of_one_call(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    agent, _gateway, events = make(project, *[MISSING_REPLY] * 3)
    report = await agent.run("read it", model="scripted")
    assert report.status == "stopped"
    assert any("keeps making the same call" in note for note in events.notes)


async def test_the_loop_stops_when_two_calls_take_turns(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "cart.py").write_text("x = 1\n", encoding="utf-8")
    agent, gateway, events = make(project, *[LIST_REPLY, READ_REPLY] * 3, "never reached")
    report = await agent.run("look", model="scripted", mode="auto")
    assert report.status == "stopped"
    assert len(gateway.requests) == 6  # The seventh request, after six calls, is never sent.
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
