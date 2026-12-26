# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Calls a model writes as text in other forms, names and arguments, and the help it gets after failed edits."""

import pytest

from anka.agent import AgentEvents
from anka.agent.arguments import tool_name
from anka.agent.edits import edited
from anka.agent.engine import _text_calls, _text_calls_at
from anka.agent.hooks import Hooks
from anka.agent.tools import MAX_READ_LINES, Toolbox, TurnContext
from anka.conversation.tools import ToolError
from anka.execution.checkpoint import CheckpointStore
from anka.models.adapters.chat_format import tool_call
from tests.scripted import MODEL
from tests.unit.test_agent import make, project  # noqa: F401 (fixture)

NAMES = ["read_file", "edit_file", "write_file", "search", "list_files", "run_command"]
READ = '{"name": "read_file", "arguments": {"path": "a.py"}}'
CART = "class Cart:\n    def total(self, items):\n        return 0\n\n    def count(self, items):\n        return 1\n"


async def run(root, name, arguments, box=None):
    box = box or Toolbox(root, AgentEvents())
    turn = TurnContext("auto", CheckpointStore(root, root.parent / "state").begin("test"))
    return await box.call(tool_call(name, arguments), turn)


# Calls in text ------------------------------------------------------------


FORMS = [
    ('Reading it.\n\n{"name": "read_file", "arguments": {"path": "a.py"}}', "Reading it."),
    (f"Reading:\n```json\n{READ}\n```", "Reading:"),
    ('{"name": "read_file", "parameters": {"path": "a.py"}}', ""),
    ("<function=read_file>\n<parameter=path>\na.py\n</parameter>\n</function>", ""),
    ('[TOOL_CALLS][{"name": "read_file", "arguments": {"path": "a.py"}}]', ""),
    ('<|python_tag|>{"name": "read_file", "arguments": {"path": "a.py"}}<|eom_id|>', ""),
]


@pytest.mark.parametrize("text, lead", FORMS)
def test_a_call_in_another_form_is_read(text, lead):
    start, calls = _text_calls_at(text, NAMES)
    assert [(item["name"], item["arguments"]) for item in calls] == [
        ("read_file", {"path": "a.py"})
    ]
    assert text[:start].strip() == lead


def test_a_list_of_calls_at_the_end_is_read_in_full():
    text = f'Two steps:\n[{READ}, {{"name": "search", "arguments": {{"pattern": "x"}}}}]'
    assert [item["name"] for item in _text_calls(text, NAMES)] == ["read_file", "search"]


@pytest.mark.parametrize(
    "text",
    [
        f"Example of a call:\n```json\n{READ}\n```",
        f"The format is:\n{READ}",
        f"Send this:\n```json\n{READ}\n```\nand wait for the result.",
        '{"name": "delete_everything", "arguments": {}}',
        '{"name": "read_file", "path": "a.py"}',
        f"Here: {READ} is it.",
    ],
)
def test_an_example_or_a_call_not_at_the_end_does_not_run(text):
    assert _text_calls(text, NAMES) == []


@pytest.mark.parametrize(
    "sent, meant",
    [
        ("Read-File", "read_file"),
        ("cat", "read_file"),
        ("bash", "run_command"),
        ("str_replace", "edit_file"),
        ("grep", "search"),
        ("ls", "list_files"),
        ("create_file", "write_file"),
    ],
)
def test_names_of_other_agents_are_understood(sent, meant):
    assert tool_name(sent, NAMES) == meant


def test_a_name_alias_is_used_only_when_its_target_is_offered():
    assert tool_name("bash", ["read_file"]) == "bash"
    assert tool_name("cat", ["cat", "read_file"]) == "cat"
    assert tool_name("Unknown_Thing", NAMES) == "Unknown_Thing"


async def test_an_alias_is_checked_under_the_real_name(project):  # noqa: F811
    box = Toolbox(project, AgentEvents())
    box.hooks = Hooks(before_tool={"read_file": "exit 2"})
    outcome = await run(project, "cat", {"path": "cart.py"}, box)
    assert outcome.failed and "a hook of the user stopped this" in outcome.content


async def test_a_call_in_another_form_runs_like_any_other(project):  # noqa: F811
    def function_call(_request):
        return (
            "Reading.\n<function=read_file>\n<parameter=path>\ncart.py\n</parameter>\n</function>"
        )

    agent, gateway, _events = make(
        project, RuntimeError("m does not support tools"), function_call, "It sums."
    )
    report = await agent.run("what?", model=MODEL)
    assert report.text == "It sums."
    assert "Result of read_file" in gateway.requests[-1].messages[-1].content


async def test_a_wrong_call_says_what_the_tool_takes(project):  # noqa: F811
    outcome = await run(project, "edit_file", {"path": "cart.py", "old_string": "0"})
    assert outcome.failed
    assert "missing argument new_text" in outcome.content
    assert "edit_file(path*, old_text, new_text, replace_all, edits)" in outcome.content
    broken = tool_call("edit_file", '{"path": "cart.py", "old_text": "0"')
    box = Toolbox(project, AgentEvents())
    turn = TurnContext("auto", CheckpointStore(project, project.parent / "state").begin("t"))
    outcome = await box.call(broken, turn)
    assert (
        outcome.failed
        and "edit_file(path*, old_text, new_text, replace_all, edits)" in outcome.content
    )


# Edits that were not found -------------------------------------------------

CURLY = "print(\u201chi\u201d)\nx = 1 \u2013 2\ny\u00a0= 3\n"


def test_typographic_marks_are_read_as_plain_ones_and_the_file_keeps_its_own():
    assert edited(CURLY, 'print("hi")', 'print("hello")') == (
        "print(\u201chello\u201d)\nx = 1 \u2013 2\ny\u00a0= 3\n"
    )
    assert edited(CURLY, "x = 1 - 2", "x = 5 - 2") == CURLY.replace("= 1 \u2013", "= 5 \u2013")
    assert edited(CURLY, "y = 3", "y = 4") == CURLY.replace("= 3", "= 4")


def test_literal_escapes_are_read_as_the_characters():
    assert edited("x = 1\ny = 2\n", "x = 1\\ny = 2", "x = 3\\ny = 4") == "x = 3\ny = 4\n"
    assert edited('s = "a"\n', 's = \\"a\\"', 's = \\"b\\"') == 's = "b"\n'


def test_left_out_lines_keep_what_the_file_has_when_new_keeps_the_marks():
    old = "class Cart:\n...\n    def count(self, items):"
    new = "class Cart:\n...\n    def count(self, items, tax):"
    assert edited(CART, old, new) == CART.replace("count(self, items)", "count(self, items, tax)")


def test_forgiving_matches_need_exactly_one_place_and_the_marks_in_new():
    with pytest.raises(ToolError):
        edited(CART, "class Cart:\n...\n    def count(self, items):", "class Cart:\n    x = 1")
    with pytest.raises(ToolError):
        edited("x\na\ny\nx\nb\ny\n", "x\n...\ny\n", "x\n...\ny\n")  # Two places.
    with pytest.raises(ToolError):
        edited("\u201ca\u201d\n\u201ca\u201d\n", '"a"', '"b"')  # Two places.
    with pytest.raises(ToolError):
        edited(CART, "no such text", "x")  # No fuzzy matching.


# Reading, writing and failed edits ----------------------------------------


async def test_a_part_of_a_long_file_cannot_be_written_back_whole(tmp_path, project):  # noqa: F811
    lines = [f"x = {number}" for number in range(MAX_READ_LINES + 50)]
    (project / "long.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (project / "cut.py").write_text("x" * 20_000 + "\n", encoding="utf-8")
    box = Toolbox(project, AgentEvents())
    for path in ("long.py", "cut.py"):
        await run(project, "read_file", {"path": path}, box)
        outcome = await run(project, "write_file", {"path": path, "content": "x = 1\n"}, box)
        assert outcome.failed, path


async def test_a_placeholder_for_left_out_code_is_refused(project):  # noqa: F811
    box = Toolbox(project, AgentEvents())
    await run(project, "read_file", {"path": "cart.py"}, box)
    before = (project / "cart.py").read_text(encoding="utf-8")
    for line in (
        "# ... existing code ...",
        "// ... rest of the file unchanged",
        "    # kodun kalanı aynı",
        "    ... kalan kısım aynı",
    ):
        content = f"def total(items):\n{line}\n"
        outcome = await run(project, "write_file", {"path": "cart.py", "content": content}, box)
        assert outcome.failed and "leaves code out" in outcome.content, line
        assert (project / "cart.py").read_text(encoding="utf-8") == before


async def test_a_placeholder_the_file_already_has_is_allowed(project):  # noqa: F811
    (project / "notes.md").write_text("Start\n... existing code ...\nEnd\n", encoding="utf-8")
    box = Toolbox(project, AgentEvents())
    await run(project, "read_file", {"path": "notes.md"}, box)
    content = "Start\n... existing code ...\nEnd, changed\n"
    assert not (
        await run(project, "write_file", {"path": "notes.md", "content": content}, box)
    ).failed


async def test_a_second_failed_edit_is_told_how_to_go_on(project):  # noqa: F811
    box = Toolbox(project, AgentEvents())
    wrong = {"path": "cart.py", "old_text": "missing", "new_text": "x"}
    first = await run(project, "edit_file", wrong, box)
    assert first.failed and "write_file it whole" not in first.content
    second = await run(project, "edit_file", wrong, box)
    assert second.failed and "Read cart.py again, then write_file it whole" in second.content
    ok = {"path": "cart.py", "old_text": "return 0", "new_text": "return 1"}
    assert not (await run(project, "edit_file", ok, box)).failed
    again = await run(project, "edit_file", wrong, box)
    assert again.failed and "write_file it whole" not in again.content


async def test_a_second_failed_edit_of_a_long_file_asks_for_a_shorter_text(project):  # noqa: F811
    (project / "long.py").write_text("x = 1\n" * 400, encoding="utf-8")
    box = Toolbox(project, AgentEvents())
    wrong = {"path": "long.py", "old_text": "missing", "new_text": "x"}
    await run(project, "edit_file", wrong, box)
    second = await run(project, "edit_file", wrong, box)
    assert "shorter" in second.content and "write_file it whole" not in second.content


async def test_prose_that_says_the_rest_is_unchanged_is_no_placeholder(project):  # noqa: F811
    text = "Only the total changed; the rest is unchanged.\n"
    outcome = await run(project, "write_file", {"path": "notes.md", "content": text})
    assert not outcome.failed, outcome.content


async def test_json_at_the_end_is_an_answer_once_the_model_makes_real_calls(project):  # noqa: F811
    answer = 'This is the entry:\n```json\n{"name": "list_files", "arguments": {}}\n```'
    agent, gateway, _events = make(project, ("read_file", {"path": "cart.py"}), answer, "Done")
    await agent.run("What does an entry look like?", model=MODEL)
    assert len(gateway.requests) == 2
