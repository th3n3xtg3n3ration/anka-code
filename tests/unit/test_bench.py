# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The benchmark's own tasks have to be fair: solvable, and not solved already."""

import json
import shutil

import pytest

from anka.agent import examples
from anka.agent.engine import _estimate, _plain
from anka.bench import BenchResult, _label, judge, run_bench, summary
from anka.bench_tasks import ALL_TASKS
from anka.execution.process import WINDOWS
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.bench_hard_more_solutions import SOLUTIONS as MORE_SOLUTIONS
from tests.unit.test_agent import needs_commands, needs_sandbox


@pytest.fixture(autouse=True)
def no_examples(monkeypatch):
    """The examples have tests of their own (test_examples.py); these tests script every reply."""

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)


BY_NAME = {task.name: task for task in ALL_TASKS}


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

SOLUTIONS.update(
    {
        "expression": {
            "expression.py": """\
import operator
import re


class ExpressionError(ValueError):
    pass


LEVELS = [
    {"+": operator.add, "-": operator.sub},
    {"*": operator.mul, "/": operator.truediv, "%": operator.mod},
]


def evaluate(text, variables=None):
    tokens = re.findall(r"\\d+\\.?\\d*|\\.\\d+|[A-Za-z_]\\w*|\\*\\*|\\S", text)[::-1]

    def binary(level):
        if level == len(LEVELS):
            return unary()
        value = binary(level + 1)
        while tokens and tokens[-1] in LEVELS[level]:
            value = LEVELS[level][tokens.pop()](value, binary(level + 1))
        return value

    def unary():
        if tokens[-1] == "-":
            tokens.pop()
            return -unary()
        value = atom()
        if tokens and tokens[-1] == "**":
            tokens.pop()
            return value ** unary()
        return value

    def atom():
        token = tokens.pop()
        if token == "(":
            value = binary(0)
            if tokens.pop() != ")":
                raise ValueError("no )")
            return value
        return (variables or {})[token] if re.match(r"[A-Za-z_]", token) else float(token)

    try:
        value = binary(0)
        if tokens:
            raise ValueError("too much")
        return value
    except (ValueError, IndexError, KeyError, ZeroDivisionError) as exc:
        raise ExpressionError(text) from exc
"""
        },
        "pool": {
            "pool.py": """\
import asyncio


class Pool:
    def __init__(self, size):
        self.free = size
        self.waiting = []

    def _next(self):
        while self.waiting:
            turn = self.waiting.pop(0)
            if not turn.done():
                turn.set_result(None)
                return
        self.free += 1

    async def run(self, job):
        if self.free:
            self.free -= 1
        else:
            turn = asyncio.get_running_loop().create_future()
            self.waiting.append(turn)
            try:
                await turn
            except asyncio.CancelledError:
                if turn.done() and not turn.cancelled():
                    self._next()
                raise
        try:
            return await job()
        finally:
            self._next()
"""
        },
        "far-away": changed(
            "far-away",
            "shop/rounding.py",
            (
                "def money(amount):\n    return round(amount)",
                "import math\n\n\ndef money(amount):\n    return math.floor(amount + 0.5)",
            ),
        ),
        "change-the-unit": {
            **changed(
                "change-the-unit",
                "net.py",
                ("5000", "5"),
                ("timeout / 1000", "timeout"),
                ("milliseconds", "seconds"),
            ),
            **changed("change-the-unit", "jobs/nightly.py", ("30000", "30")),
            **changed("change-the-unit", "jobs/hourly.py", ("1500", "1.5")),
            **changed("change-the-unit", "jobs/quick.py", ("250", "0.25")),
            **changed("change-the-unit", "settings.py", ("2000", "2"), ("60000", "60")),
            **changed("change-the-unit", "services.py", (" / 1000", "")),
        },
        "go-spans": changed(
            "go-spans",
            "spans.go",
            ("\tsort.Slice", "\tspans = append([]Span{}, spans...)\n\tsort.Slice"),
            ("span.From < result[last].To {", "span.From <= result[last].To+1 {"),
            (
                "\t\t\tresult[last].To = span.To\n",
                "\t\t\tif span.To > result[last].To {\n\t\t\t\tresult[last].To = span.To\n\t\t\t}\n",
            ),
        ),
        "js-emitter": changed(
            "js-emitter",
            "emitter.js",
            ("this.listeners = {}", "this.listeners = new Map()"),
            (
                "    this.listeners[name] = this.listeners[name] || []\n",
                "    const own = { listener }\n",
            ),
            (
                "    this.listeners[name].push(listener)\n",
                "    this.listeners.set(name, [...(this.listeners.get(name) || []), own])\n",
            ),
            (
                "() => this.listeners[name].splice(this.listeners[name].indexOf(listener), 1)",
                "() => this.listeners.set(name, this.listeners.get(name).filter((x) => x !== own))",
            ),
            (
                "    if (!this.listeners[name]) return false\n",
                "    const all = this.listeners.get(name) || []\n    if (!all.length) return false\n",
            ),
            (
                "const listener of this.listeners[name]) listener(...args)",
                "const own of all) own.listener(...args)",
            ),
        ),
    }
)

SOLUTIONS.update(MORE_SOLUTIONS)


def build(task, folder, changes=()):
    for name, text in {**task.files, **dict(changes)}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@needs_sandbox
@pytest.mark.parametrize("task", ALL_TASKS, ids=lambda task: task.name)
async def test_a_right_solution_counts_and_the_start_does_not(task, tmp_path):
    if task.needs and shutil.which(task.needs) is None:
        pytest.skip(f"{task.needs} is not installed")
    if WINDOWS and task.needs:
        pytest.skip("the sandbox of Windows runs only Python")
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


FIXER = """
import pathlib, sys
assert sys.argv[1].startswith("Users say") or len(sys.argv[1]) > 20
path = pathlib.Path("pages.py")
text = path.read_text().replace("total // size", "-(-total // size)")
path.write_text(text.replace("number * size", "(number - 1) * size"))
"""


@needs_commands
async def test_other_agents_do_the_same_tasks(tmp_path):
    (tmp_path / "fixer.py").write_text(FIXER, encoding="utf-8")
    python = shutil.which("python3")
    good = f"{python} {tmp_path / 'fixer.py'} {{request}}"
    lazy = "echo {request} > /dev/null"
    broken = "echo out of credit {request} >/dev/null; echo no credit; exit 3"
    results = await run_bench([], [BY_NAME["fix-pages"]], agents=[good, lazy, broken])
    assert [item.solved for item in results] == [True, False, False]
    assert "+    " in results[0].diff and "pages.py" in results[0].diff and not results[1].diff
    assert results[2].reason == "ended with exit code 3: no credit"
    lines = summary(results)
    assert lines[0]["solved"] == 1 and lines[0]["tokens"] is None


async def test_an_agent_that_hangs_is_stopped():
    [result] = await run_bench(
        [], [BY_NAME["fix-pages"]], agents=["sleep 60 # {request}"], timeout_seconds=0.5
    )
    assert "not finished" in result.reason and result.seconds < 10


@needs_sandbox
async def test_free_names_the_model_that_answered(tmp_path):
    fix = call("write_file", path="config.py", content=SOLUTIONS["find-the-cause"]["config.py"])
    gateway = ScriptedGateway([call("read_file", path="config.py"), fix], "Done.")
    [result] = await run_bench(["free"], [BY_NAME["find-the-cause"]], gateway=gateway)
    assert result.solved
    assert result.model == f"free: {MODEL}"
    assert {request.model_name for request in gateway.requests} == {"openrouter/free"}


def test_a_free_result_names_each_model_that_answered():
    assert _label("free", ["a/x", "b/y"]) == "free: a/x, b/y"
    assert _label("free", []) == "free: no model answered"
    assert _label("gpt-fixed", ["other"]) == "gpt-fixed"
    assert _label(None, ["other"]) == "other"


def test_free_results_that_answered_differently_are_not_mixed():
    def result(model):
        return BenchResult(
            task="fix-pages",
            model=model,
            solved=True,
            reason="",
            seconds=1.0,
            requests=1,
            tokens=10,
            cost_usd=0.0,
            repairs=0,
        )

    lines = summary([result("free: a/x"), result("free: b/y"), result("free: a/x")])
    assert [(line["model"], line["tasks"]) for line in lines] == [
        ("free: a/x", 2),
        ("free: b/y", 1),
    ]
