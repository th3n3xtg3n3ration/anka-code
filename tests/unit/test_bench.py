"""The benchmark's own tasks have to be fair: solvable, and not solved already."""

import json

import pytest

from anka.agent.engine import _estimate, _plain
from anka.bench import judge, run_bench, summary
from anka.bench_tasks import TASKS
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import needs_sandbox

BY_NAME = {task.name: task for task in TASKS}


def changed(task, name, *replacements):
    text = BY_NAME[task].files[name]
    for old, new in replacements:
        assert old in text
        text = text.replace(old, new)
    return {name: text}


SOLUTIONS = {
    "fix-pages": changed(
        "fix-pages",
        "pages.py",
        ("total // size", "-(-total // size)"),
        ("number * size", "(number - 1) * size"),
    ),
    "find-the-cause": changed(
        "find-the-cause", "config.py", ('line.split("=")', 'line.split("=", 1)')
    ),
    "rename-everywhere": {
        **changed("rename-everywhere", "prices.py", ("calc", "total_with_tax")),
        **changed("rename-everywhere", "invoice.py", ("calc", "total_with_tax")),
        **changed("rename-everywhere", "report.py", ("import calc", "import total_with_tax")),
        **changed("rename-everywhere", "plugins.py", ("calc", "total_with_tax")),
        **changed("rename-everywhere", "test_prices.py", ("calc", "total_with_tax")),
    },
    "two-bugs": changed(
        "two-bugs",
        "history.py",
        ("entries=[]", "entries=()"),
        ("= entries", "= list(entries)"),
        ("pop()", "pop(0)"),
    ),
    "write-tests": {
        "test_duration.py": "import pytest\n\nfrom duration import seconds\n\n\ndef test_all():\n"
        '    assert seconds("1h 30m") == 5400\n    assert seconds("45s") == 45\n'
        '    with pytest.raises(ValueError):\n        seconds("x")\n'
    },
    "add-a-command": changed(
        "add-a-command",
        "todo.py",
        (
            '    if arguments == ["list"]:',
            '    if arguments[:1] == ["done"] and len(arguments) == 2:\n'
            "        if arguments[1] not in map(str, range(1, len(items) + 1)):\n"
            '            raise SystemExit(f"no item {arguments[1]}")\n'
            '        items[int(arguments[1]) - 1]["done"] = True\n'
            "        path.write_text(json.dumps(items))\n"
            '        return f"done {arguments[1]}"\n'
            '    if arguments == ["list"]:',
        ),
        (
            "{item['text']}\"",
            '{item[\'text\']}" + (" (done)" if item["done"] else "")',
        ),
    ),
}


def build(task, folder, changes=()):
    for name, text in {**task.files, **dict(changes)}.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@needs_sandbox
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
async def test_a_right_solution_counts_and_the_start_does_not(task, tmp_path):
    (tmp_path / "start").mkdir()
    assert await judge(task, build(task, tmp_path / "start"))
    (tmp_path / "end").mkdir()
    assert await judge(task, build(task, tmp_path / "end", SOLUTIONS[task.name])) == ""


@needs_sandbox
async def test_results_name_what_went_wrong():
    fix = call("write_file", path="config.py", content=SOLUTIONS["find-the-cause"]["config.py"])
    gateway = ScriptedGateway(
        [call("read_file", path="config.py"), fix],
        "Done.",
        "I cannot do this.",
    )
    seen = []
    results = await run_bench(
        [MODEL],
        [BY_NAME["find-the-cause"], BY_NAME["two-bugs"]],
        gateway=gateway,
        on_result=seen.append,
    )
    assert [result.solved for result in results] == [True, False] and seen == results
    assert "changed nothing: I cannot do this." in results[1].reason
    [line] = summary(results)
    assert (line["solved"], line["tasks"], line["model"]) == (1, 2, MODEL)
    # The model never sees what decides.
    sent = json.dumps([[item.content for item in r.messages] for r in gateway.requests])
    assert "test_hidden" not in sent


async def test_a_changed_file_that_had_to_stay_fails_the_task(tmp_path):
    task = BY_NAME["write-tests"]
    build(task, tmp_path, {"duration.py": "x = 1\n"})
    assert await judge(task, tmp_path) == "duration.py was changed"


def test_text_in_other_languages_is_not_counted_as_escapes():
    turkish = [{"id": "1", "name": "write_file", "arguments": {"content": "çğışöü" * 1_000}}]
    message = AnkaMessage(MessageRole.ASSISTANT, "", {"tool_calls": turkish})
    assert _estimate([message]) < 2_000
    assert "çğışöü" in _plain([message])[0].content
