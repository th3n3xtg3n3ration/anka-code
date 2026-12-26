# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What Anka is doing: the plan in the flow, the activity line, and the panel with its keys."""

import asyncio
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.agent.mcp import PREFIX
from anka.cli.ui.activity import MAX_PLAN_LINES, Activity, group_of, words
from anka.cli.ui.activity_view import ActivityPanel
from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen

ALL_TOOLS = [
    "list_files", "search", "code_map", "read_file", "edit_file", "write_file", "delete_file",
    "rename_symbol", "run_command", "fetch_url", "update_plan", "ask_user", "start_program",
    "read_program", "stop_program", "watch_program", "remember", "forget", "research",
    "ask_agent", "delegate_task", "apply_delegated", "use_skill", "use_console",
    "look_at_page", "use_page",
]  # fmt: skip


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def plan(*pairs):
    return [{"step": text, "status": status} for text, status in pairs]


def make(clock=None, programs=(), queued=0):
    clock = clock or Clock()
    activity = Activity(clock, read_programs=lambda: programs, read_queue=lambda: queued)
    return activity, clock


@pytest.mark.parametrize("name", ALL_TOOLS)
def test_every_tool_has_words_and_no_raw_name(name):
    text = words(name, {"path": "cart.py", "command": "pytest -q", "pattern": "total"})
    assert text and name not in text and "_" not in text


def test_an_mcp_tool_is_named_by_server_and_tool():
    assert words(f"{PREFIX}github__list_issues", {}) == "Using github: list issues"


def test_the_words_name_their_object():
    assert words("read_file", {"path": "cart.py"}) == "Reading cart.py"
    assert words("edit_file", {"path": "cart.py"}) == "Changing cart.py"
    assert words("run_command", {"command": "pytest -q"}) == "Running the tests (pytest -q)"
    assert words("run_command", {"command": "git status"}) == "Running a command (git status)"


def test_without_a_plan_actions_fall_into_groups_in_order():
    activity, _ = make()
    activity.begin_turn()
    for name, args in [
        ("read_file", {"path": "a.py"}),
        ("search", {"pattern": "x"}),
        ("edit_file", {"path": "a.py"}),
        ("run_command", {"command": "pytest -q"}),
        ("run_command", {"command": "git status"}),
    ]:
        activity.action_started(name, args)
        activity.action_finished(name)
    assert [group.text for group in activity.groups] == [
        "Looking around",
        "Changing files",
        "Running tests",
        "Checking",
    ]
    assert len(activity.groups[0].actions) == 2
    assert group_of("unknown_tool", {}) == "Checking"


def test_a_new_plan_is_printed_whole_and_then_only_what_changes():
    activity, clock = make()
    activity.begin_turn()
    notes = activity.set_plan(plan(("Read the cart", "in_progress"), ("Add the field", "pending")))
    assert [note.kind for note in notes] == ["head", "item", "item"]
    assert (notes[0].done, notes[0].total) == (0, 2)
    activity.action_started("read_file", {"path": "cart.py"})
    clock.now += 14
    activity.action_finished("read_file")
    notes = activity.set_plan(plan(("Read the cart", "done"), ("Add the field", "in_progress")))
    assert [(note.kind, note.text, note.done) for note in notes] == [("done", "Read the cart", 1)]
    assert notes[0].seconds == pytest.approx(14.0)
    assert (
        activity.set_plan(plan(("Read the cart", "done"), ("Add the field", "in_progress"))) == []
    )


def test_a_step_done_without_an_action_shows_no_time():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Think", "in_progress")))
    notes = activity.set_plan(plan(("Think", "done")))
    assert notes[0].seconds < 0


def test_a_new_step_is_printed_and_a_long_plan_is_cut():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("A", "done"), ("B", "pending")))
    notes = activity.set_plan(plan(("A", "done"), ("B", "pending"), ("C", "pending")))
    assert [(note.kind, note.text) for note in notes] == [("new", "C")]
    long = [{"step": f"s{i}", "status": "pending"} for i in range(MAX_PLAN_LINES + 5)]
    printed = activity.set_plan(long)
    items = [note for note in printed if note.kind == "item"]
    assert len(items) == MAX_PLAN_LINES
    assert printed[-1].kind == "more" and printed[-1].text == "5"


def test_actions_belong_to_the_step_in_progress_and_keep_their_output():
    activity, clock = make()
    activity.begin_turn()
    activity.set_plan(plan(("Write the test", "in_progress")))
    action = activity.action_started("run_command", {"command": "pytest -q"})
    clock.now += 8
    activity.action_finished(
        "run_command", failed=True, output="\n".join(str(i) for i in range(500))
    )
    step = activity.steps[0]
    assert step.actions == [action] and not action.running and action.failed
    assert len(action.output) == 200 and action.output[-1] == "499"
    assert action.seconds(clock.now) == pytest.approx(8.0)


def test_a_step_keeps_at_most_thirty_actions():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Look", "in_progress")))
    for index in range(35):
        activity.action_started("read_file", {"path": f"f{index}.py"})
        activity.action_finished("read_file")
    assert len(activity.steps[0].actions) == 30


def test_helpers_count_while_they_run_and_programs_come_from_the_console():
    clock = Clock()
    programs = [("npm run dev", clock.now)]
    activity, _ = make(clock, programs=programs, queued=1)
    activity.begin_turn()
    activity.sample()
    activity.action_started("ask_agent", {"agent": "reviewer", "task": "check"})
    assert activity.counts() == {"tasks": 2, "helpers": 1, "programs": 1}
    activity.action_finished("ask_agent")
    assert activity.counts()["helpers"] == 0


def test_sampling_reads_the_console_at_most_once_a_second():
    calls = []
    clock = Clock()
    activity = Activity(clock, read_programs=lambda: calls.append(1) or (), read_queue=lambda: 0)
    activity.sample()
    activity.sample()
    clock.now += 1.5
    activity.sample()
    assert len(calls) == 2


def test_the_turn_end_leaves_an_open_step_open():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Write", "in_progress")))
    activity.end_turn()
    assert activity.steps[0].status == "in_progress"
    assert activity.counts()["tasks"] == 0


def test_the_activity_line_counts_what_runs_and_is_empty_when_nothing_does():
    activity, _ = make()
    panel = ActivityPanel(activity)
    assert panel.line(60) == []
    activity.begin_turn()
    assert not activity.has_line()  # The box already says that the request runs.
    activity.action_started("ask_agent", {"agent": "reader", "task": "Read the docs"})
    text = "".join(fragment[1] for fragment in panel.line(60))
    assert activity.has_line() and "1 helper" in text and "Ctrl+T details" in text
    activity.action_finished("ask_agent")
    activity.end_turn()
    assert panel.line(60) == []


def test_the_panel_shows_the_plan_and_opens_a_step_in_place():
    clock = Clock()
    activity, _ = make(clock)
    activity.begin_turn()
    activity.set_plan(plan(("Read the cart", "done"), ("Write the test", "in_progress")))
    activity.action_started("run_command", {"command": "pytest -q tests/test_cart.py"})
    activity.action_finished("run_command", output="collected 3 items\n3 passed")
    panel = ActivityPanel(activity)
    panel.show()
    assert panel.selected == "step1"
    shown = "".join(fragment[1] for fragment in panel.text(60, 12))
    assert "Plan  1/2" in shown and "Write the test" in shown and "Read the cart" in shown
    assert "Ctrl+T or esc closes" in shown
    panel.enter()
    assert "step1" in panel.expanded
    panel.move(-1)
    assert panel.selected == "step0"
    panel.enter()  # Read the cart has no action: nothing opens
    assert panel.expanded == {"step1"}


def test_a_click_on_a_row_chooses_and_opens_it():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Read", "in_progress")))
    activity.action_started("read_file", {"path": "a.py"})
    activity.action_finished("read_file")
    panel = ActivityPanel(activity)
    panel.show()
    panel.click("step0")
    assert panel.selected == "step0" and "step0" in panel.expanded


def test_the_panel_fits_the_space_it_is_given():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan([{"step": f"step number {i}", "status": "pending"} for i in range(12)])
    panel = ActivityPanel(activity)
    panel.show()
    panel.move(11)
    fragments = panel.text(60, 10)
    assert fragments.count(("", "\n")) <= 9
    assert "step number 11" in "".join(fragment[1] for fragment in fragments)


def make_screen(tmp_path, pipe):
    return Screen(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


async def test_keys_go_to_the_panel_only_while_the_box_is_empty(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        activity, _ = make()
        activity.begin_turn()
        activity.set_plan(plan(("Read", "in_progress"), ("Write", "pending")))
        screen.activity = ActivityPanel(activity)
        sent = []
        screen.on_submit = sent.append
        reading = asyncio.ensure_future(screen.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x14")  # Ctrl+T
        await asyncio.sleep(0.1)
        assert screen.activity.open
        pipe.send_text("\x1b[B")  # down: the panel moves, the box is not touched
        await asyncio.sleep(0.1)
        assert screen.activity.selected == "step1" and screen.buffer.text == ""
        pipe.send_text("hi")  # typing always goes to the box
        await asyncio.sleep(0.1)
        assert screen.buffer.text == "hi"
        pipe.send_text("\x1b")  # Escape with text in the box: closes the panel
        await asyncio.sleep(1.5)  # Escape waits its timeout: it may start a longer key sequence
        assert not screen.activity.open and screen.buffer.text == "hi"
        pipe.send_text("\r")
        await asyncio.sleep(0.1)
        assert sent == ["hi"]
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


def test_a_sentence_between_tools_is_the_told_line_of_the_step_and_changes_no_status():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Write the test", "in_progress")))
    activity.say("Found: the cart total is wrong")
    assert activity.steps[0].told == "Found: the cart total is wrong"
    assert activity.steps[0].status == "in_progress"
    panel = ActivityPanel(activity)
    assert "step0.say" in [row.key for row in panel.rows()]
    panel.show()
    panel.selected = "step0.say"
    panel.enter()
    shown = " ".join("".join(f[1] for f in panel.text(60, 30)).split())
    assert "Found: the cart total is wrong" in shown


def test_without_a_plan_a_sentence_titles_the_actions_after_it():
    activity, _ = make()
    activity.begin_turn()
    activity.say("Looking at the cart code")
    activity.action_started("read_file", {"path": "cart.py"})
    activity.action_finished("read_file")
    activity.action_started("edit_file", {"path": "cart.py"})
    activity.action_finished("edit_file")
    assert [group.text for group in activity.groups] == ["Looking at the cart code"]
    assert activity.groups[0].titled and len(activity.groups[0].actions) == 2


def test_a_long_sentence_is_cut_to_one_line_and_opened_whole():
    activity, _ = make()
    activity.begin_turn()
    sentence = "Found " + " ".join(f"word{i}" for i in range(40)) + " the end"
    activity.say(sentence)
    panel = ActivityPanel(activity)
    panel.show()
    first = "".join(f[1] for f in panel.text(60, 30))
    assert "word39" not in first and "…" in first
    panel.selected = "group0"
    panel.enter()
    whole = " ".join("".join(f[1] for f in panel.text(60, 60)).split())
    assert "the end" in whole and "word39" in whole


def test_a_sentence_without_actions_leaves_no_step_and_no_status_changes_at_the_end():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Write", "in_progress")))
    activity.say("I will write it now")
    activity.say("Final answer")
    activity.end_turn()
    assert activity.groups == []
    assert activity.steps[0].status == "in_progress"


def test_the_model_text_between_tools_reaches_the_activity(tmp_path):
    from rich.console import Console

    from anka.cli.ui.agent_view import AgentView

    view = AgentView(Console(file=StringIO(), width=80), None)
    view.begin()
    view.message("Found the bug in the total")
    assert view.activity.groups[0].titled
    assert view.activity.groups[0].text == "Found the bug in the total"


def test_a_sentence_said_with_the_plan_goes_to_the_step_in_progress():
    activity, _ = make()
    activity.begin_turn()
    activity.say("I will read the cart first.")
    activity.set_plan(plan(("Read the cart", "in_progress"), ("Fix", "pending")))
    assert activity.groups == []
    assert activity.steps[0].told == "I will read the cart first."
    assert activity.steps[0].status == "in_progress"


def test_a_request_without_anything_yet_shows_that_it_thinks():
    activity, _ = make()
    activity.begin_turn()
    shown = "".join(fragment[1] for fragment in ActivityPanel(activity).text(60, 10))
    assert "Thinking" in shown and "Nothing is running" not in shown


def test_writing_the_plan_is_not_an_action_of_a_step():
    activity, _ = make()
    activity.begin_turn()
    activity.say("I will read the cart first.")
    activity.action_started("update_plan", {"steps": []})
    activity.action_finished("update_plan")
    assert activity.groups[0].actions == []
    assert activity.groups[0].titled


def test_the_chosen_row_is_reversed():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Read", "in_progress"), ("Write", "pending")))
    panel = ActivityPanel(activity)
    panel.show()
    panel.move(1)
    styles = {fragment[0] for fragment in panel.text(60, 10) if "Write" in fragment[1]}
    assert styles == {"class:muted reverse"}


def test_a_long_step_keeps_its_newest_actions():
    activity, _ = make()
    activity.begin_turn()
    activity.set_plan(plan(("Write", "in_progress")))
    for number in range(40):
        activity.action_started("read_file", {"path": f"f{number}.py"})
        activity.action_finished("read_file")
    shown = [action.words for action in activity.steps[0].actions]
    assert len(shown) == 30 and "f39.py" in shown[-1]


@pytest.mark.parametrize(
    "command, expected",
    [
        ("python -m pytest -q", True),
        ("npm run test", True),
        ("go test ./...", True),
        ("make test", True),
        ("ls tests/", False),
        ("cat latest.txt", False),
        ("git add tests/test_cart.py", False),
    ],
)
def test_only_a_test_run_is_called_one(command, expected):
    assert (words("run_command", {"command": command}).startswith("Running the tests")) is expected
