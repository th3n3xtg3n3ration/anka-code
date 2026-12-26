# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Same calls, old code and new code: what a change changed, found by running it."""

import sys
import time

import pytest

from anka.agent import examples
from anka.bench_tasks import ALL_TASKS
from anka.execution import validation
from anka.execution.behaviour import (
    MUTATION,
    Difference,
    behaviour_request,
    first_difference,
    shrink,
)
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.scripted import MODEL, call
from tests.unit.bench_hard_more_solutions import SOLUTIONS as MORE
from tests.unit.test_agent import make, needs_sandbox
from tests.unit.test_bench import SOLUTIONS


@pytest.fixture(autouse=True)
def no_examples(monkeypatch):
    """The examples have tests of their own (test_examples.py); these tests script every reply."""

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)


BY_NAME = {task.name: task for task in ALL_TASKS}
TEST_M = "from m import {names}\n\n\ndef test_it():\n    {body}\n"


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def change(root, name, after):
    path = root / name
    before = path.read_bytes() if path.exists() else None
    return FileChange(name, before, after.encode("utf-8"))


@pytest.fixture
def python(monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _m=("pytest",): sys.executable
    )
    # On a busy computer the smallest case takes longer to find.
    for name in ("BEHAVIOUR_SECONDS", "BEHAVIOUR_CONFIRM_SECONDS", "BEHAVIOUR_SHRINK_SECONDS"):
        monkeypatch.setattr(validation, name, 60.0)


async def differences(root, changes):
    validator = WorkspaceValidator(root)
    report = await validator.validate_async(changes)
    assert report.status is ValidationStatus.PASSED, report.output
    return await validator.behaviour_async(changes, report)


def texts(found):
    return [item.text() for item in found]


@needs_sandbox
async def test_the_same_calls_give_other_answers_and_the_smallest_is_named(tmp_path, python):
    write(tmp_path, {"m.py": "def double(n):\n    return n * 2\n"})
    write(tmp_path, {"test_m.py": TEST_M.format(names="double", body="assert double(3) == 6")})
    changes = [change(tmp_path, "m.py", "def double(n):\n    return n * 2 if n >= 0 else 0\n")]
    found = await differences(tmp_path, changes)
    assert texts(found) == ["double(-1): -2 -> 0"]
    assert found[0].kind == "result" and found[0].path == "m.py"


@needs_sandbox
@pytest.mark.parametrize(
    "old, new, name",
    [
        (
            "import random\n\n\ndef roll(n):\n    return random.random() * n\n",
            "import random\n\n\ndef roll(n):\n    return random.random() * n + 0\n",
            "roll",
        ),
        (
            "import time\n\n\ndef stamp(n):\n    return time.time() * 0 + n\n",
            "import time\n\n\ndef stamp(n):\n    return time.time() * 0 + n + 0 * time.time()\n",
            "stamp",
        ),
    ],
)
async def test_a_result_that_is_random_or_timed_is_skipped(tmp_path, python, old, new, name):
    write(tmp_path, {"m.py": old})
    write(tmp_path, {"test_m.py": TEST_M.format(names=name, body=f"assert {name}(1) is not None")})
    assert await differences(tmp_path, [change(tmp_path, "m.py", new)]) == []


@needs_sandbox
async def test_a_changed_function_that_hangs_is_stopped_and_named(tmp_path, python):
    write(tmp_path, {"m.py": "def count(n):\n    return n\n"})
    write(tmp_path, {"test_m.py": TEST_M.format(names="count", body="assert count(0) == 0")})
    new = "def count(n):\n    while n > 0:\n        pass\n    return n\n"
    started = time.monotonic()
    found = await differences(tmp_path, [change(tmp_path, "m.py", new)])
    assert time.monotonic() - started < 60
    assert any("does not end" in item.now and item.kind == "hang" for item in found), texts(found)


@needs_sandbox
async def test_a_class_with_method_sequences_is_found(tmp_path, python):
    old = (
        "class Box:\n    def __init__(self):\n        self.items = {}\n\n"
        "    def put(self, key, value):\n        self.items[key] = value\n\n"
        "    def keys(self):\n        return sorted(self.items)\n"
    )
    new = old.replace(
        "        self.items[key] = value\n",
        "        self.items[key] = value\n        self.order = getattr(self, 'order', []) + [key]\n",
    ).replace(
        "        return sorted(self.items)\n", "        return list(getattr(self, 'order', []))\n"
    )
    write(tmp_path, {"m.py": old})
    body = "box = Box()\n    box.put(1, 'a')\n    box.put(2, 'b')\n    assert box.keys() == [1, 2]"
    write(tmp_path, {"test_m.py": TEST_M.format(names="Box", body=body)})
    found = await differences(tmp_path, [change(tmp_path, "m.py", new)])
    assert any(
        "box.put(0,'a'); box.put(0,'b'); box.keys()" in item.calls
        and item.before == "[0]"
        and item.now == "[0, 0]"
        for item in found
    ), texts(found)


@needs_sandbox
async def test_a_leak_through_a_returned_value_is_found(tmp_path, python):
    write(tmp_path, {"m.py": "def load():\n    return {'hosts': []}\n"})
    write(
        tmp_path, {"test_m.py": TEST_M.format(names="load", body="assert load() == {'hosts': []}")}
    )
    new = "HOSTS = []\n\n\ndef load():\n    return {'hosts': HOSTS}\n"
    found = await differences(tmp_path, [change(tmp_path, "m.py", new)])
    leaks = [item for item in found if "change the returned value" in item.calls]
    assert leaks and leaks[0].now == "{'hosts': ['<changed by the check>']}", texts(found)


@needs_sandbox
async def test_a_function_no_test_reaches_is_tried_with_recorded_values(tmp_path, python):
    old = "def total(a, b=0):\n    return a + b\n\n\ndef spread(a, b):\n    return a - b\n"
    write(tmp_path, {"m.py": old})
    write(tmp_path, {"test_m.py": TEST_M.format(names="total", body="assert total(1, 2) == 3")})
    new = old.replace("return a - b", "return a + b")
    found = await differences(tmp_path, [change(tmp_path, "m.py", new)])
    assert texts(found) == ["spread(1,1): 0 -> 2"], texts(found)


@needs_sandbox
async def test_secret_values_are_not_shown_to_anyone(tmp_path, python):
    token = "sk-ant-" + "a" * 20
    write(tmp_path, {"m.py": "def check(token):\n    return len(token) > 0\n"})
    write(
        tmp_path,
        {"test_m.py": TEST_M.format(names="check", body=f"assert check({token!r}) is False")},
    )
    found = await differences(
        tmp_path, [change(tmp_path, "m.py", "def check(token):\n    return len(token) > 30\n")]
    )
    assert found, "the change should show"
    shown = " ".join(texts(found))
    assert token not in shown and "[redacted]" in shown


async def test_no_sandbox_means_nothing_runs(tmp_path, python, monkeypatch):
    write(tmp_path, {"m.py": "def f(n):\n    return n\n"})
    changes = [change(tmp_path, "m.py", "def f(n):\n    return n + 1\n")]
    monkeypatch.setattr(validation, "isolation_available", lambda: False)
    monkeypatch.setattr(validation, "run_isolated", lambda *_a, **_k: pytest.fail("ran"))
    report = validation.ValidationReport(ValidationStatus.PASSED, duration_seconds=1.0)
    assert await WorkspaceValidator(tmp_path).behaviour_async(changes, report) == []


def wrong_index(text):
    """The sorted-index solution with duplicate keys, as a model wrote it in the transcript."""
    text = text.replace("class Index:", "import bisect\n\n\nclass Index:")
    text = text.replace(
        "        self.items = {}\n", "        self.items = {}\n        self.sorted_keys = []\n"
    )
    text = text.replace(
        "        self.items[key] = value\n",
        "        self.items[key] = value\n        bisect.insort(self.sorted_keys, key)\n",
    )
    text = text.replace(
        "        return [self.items[key] for key in sorted(self.items) if low <= key <= high]",
        "        left = bisect.bisect_left(self.sorted_keys, low)\n"
        "        right = bisect.bisect_right(self.sorted_keys, high)\n"
        "        return [self.items[key] for key in self.sorted_keys[left:right]]",
    )
    text = text.replace(
        "        del self.items[key]\n        return True\n",
        "        if key in self.items:\n            del self.items[key]\n            index = bisect.bisect_left(self.sorted_keys, key)\n"
        "            if index < len(self.sorted_keys) and self.sorted_keys[index] == key:\n"
        "                self.sorted_keys.pop(index)\n            return True\n        return False\n",
    )
    return text.replace(
        "        return sorted(self.items)", "        return list(self.sorted_keys)"
    )


@needs_sandbox
async def test_the_wrong_sorted_index_is_found(tmp_path, python):
    task = BY_NAME["sorted-index"]
    write(tmp_path, task.files)
    old = task.files["index.py"]
    found = await differences(tmp_path, [change(tmp_path, "index.py", wrong_index(old))])
    assert any(
        "index.range(1,1)" in item.calls and item.before == "['a']" and item.now == "['a', 'a']"
        for item in found
    ), texts(found)


@needs_sandbox
async def test_the_right_sorted_index_is_quiet(tmp_path, python):
    task = BY_NAME["sorted-index"]
    write(tmp_path, task.files)
    right = {**SOLUTIONS, **MORE}["sorted-index"]
    assert (
        await differences(tmp_path, [change(tmp_path, name, text) for name, text in right.items()])
        == []
    )


@needs_sandbox
async def test_the_engine_tells_the_model_once_when_the_change_has_tests(tmp_path, python):
    write(tmp_path, {"m.py": "def total(a, b):\n    return a + b\n"})
    write(tmp_path, {"test_m.py": TEST_M.format(names="total", body="assert total(1, 2) == 3")})
    edit = call(
        "edit_file",
        path="m.py",
        old_text="return a + b",
        new_text="return a + b + (1 if a == 0 else 0)",
    )
    more = call(
        "edit_file",
        path="test_m.py",
        old_text="assert total(1, 2) == 3",
        new_text="assert total(1, 2) == 3\n    assert total(0, 2) == 3",
    )
    agent, gateway, _events = make(
        tmp_path,
        call("read_file", path="m.py"),
        edit,
        call("read_file", path="test_m.py"),
        more,
        "Done.",
        "Looked at it.",
        validate=True,
    )
    report = await agent.run("add", model=MODEL, mode="auto")
    assert report.behaviour and report.behaviour[0].startswith("total(")
    notes = [str(item.content) for item in gateway.requests[-1].messages]
    assert sum("on the same calls" in note for note in notes) == 1


@needs_sandbox
async def test_new_files_new_parameters_and_number_types_are_no_change_of_behaviour(
    tmp_path, python
):
    write(tmp_path, {"m.py": "def rate(n):\n    return n / 2\n"})
    changes = [
        change(
            tmp_path, "m.py", "def rate(n, by=2):\n    return n // by if n % by == 0 else n / by\n"
        ),
        change(tmp_path, "extra.py", "def twice(n):\n    return n * 2\n"),
        change(
            tmp_path,
            "test_m.py",
            "from extra import twice\nfrom m import rate\n\n\n"
            "def test_it():\n    assert rate(4) == 2 and rate(9, 3) == 3 and twice(2) == 4\n",
        ),
    ]
    assert texts(await differences(tmp_path, changes)) == []


def test_not_a_number_is_the_same_as_itself():
    answer = [{"r": {"t": "float", "v": "nan"}}]
    assert first_difference(answer, [dict(answer[0])]) is None


def test_a_leak_is_explained_to_the_model():
    leaks = Difference(
        "load(); change the returned value; load()", "result", "[]", f"['{MUTATION}']", "m.py"
    )
    assert "changes what the next caller gets" in behaviour_request([leaks])
    fixed = Difference(leaks.calls, "result", leaks.now, leaks.before, "m.py")
    assert "next caller" not in behaviour_request([fixed])


def test_a_call_that_was_slow_once_is_not_said_to_hang():
    step = {"file": "m.py", "call": "f", "args": [8]}
    asked = []

    def pair(candidates):
        asked.append(candidates)
        slow = len(asked) == 2  # Only while smaller cases are tried.
        return [([{"r": 1}], [{"hang": 1}] if slow else [{"r": 2}]) for _ in candidates]

    steps, old, now = shrink([step], pair)
    assert (steps, old, now) == ([step], [{"r": 1}], [{"r": 2}])


@needs_sandbox
async def test_waiting_for_the_computer_is_no_hang(tmp_path, python):
    # Longer than the limit for work, without any work, as on a computer that is busy.
    old = "import time\n\n\ndef f(n):\n    return n\n"
    new = old.replace("    return n", "    time.sleep(1.5 if n == 1 else 0)\n    return n")
    write(tmp_path, {"m.py": old, "test_m.py": TEST_M.format(names="f", body="assert f(1) == 1")})
    assert texts(await differences(tmp_path, [change(tmp_path, "m.py", new)])) == []
