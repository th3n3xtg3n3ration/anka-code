# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests that limits in new code are tried the other way."""

import shutil
import sys
from dataclasses import replace

import pytest

from anka.execution import validation
from anka.execution.boundaries import MAX_TRIES, twists
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, needs_commands, needs_sandbox
from tests.unit.test_unattended import make as make_executor


def change(path, after, before=""):
    return FileChange(path, before.encode(), after.encode())


def seen(path, after, before="", untested=()):
    found = twists([change(path, after, before)], {path: list(untested)})
    return [(twist.line, twist.now) for twist in found]


@pytest.mark.parametrize(
    "line, other",
    [
        ("if a < b: pass", "if a <= b: pass"),
        ("if é_ü >= 'ğ' : pass", "if é_ü > 'ğ' : pass"),
        ("x = a or 1", "x = (1 if a is None else a)"),
        ("x = f(a[0] or 'none')", "x = f(('none' if a[0] is None else a[0]))"),
        ("if a and f(b): pass", "if a or f(b): pass"),
        ("x = a or b", "x = a and b"),
        ("x = a or ''", None),  # An empty default mostly means the same.
        ("x = a or []", "x = a and []"),
        ("x = 1 < a < 3", None),
        ("x = a == b", None),
        ("x = '1 < 2'  # 3 < 4", None),
        ("x = f'{a < b}'", None),
        ("x = (", None),
    ],
)
def test_limits_in_python(line, other):
    assert seen("m.py", f"# ş\n{line}\n") == ([(2, other)] if other else [])
    assert seen("m.py", f"\ufeff{line}\r\n") == ([(1, other)] if other else [])


@pytest.mark.parametrize(
    "path, line, other",
    [
        ("m.js", "const n = item.n || 1", "const n = item.n ?? 1"),
        ("m.ts", "const n = a || 'none'", "const n = a ?? 'none'"),
        ("m.js", "const n = a || 0", "const n = a && 0"),
        ("m.js", "if (ü.length > 3) {}", "if (ü.length >= 3) {}"),
        ("m.go", "if a <= b {", "if a < b {"),
        ("m.go", "ok := a || b", "ok := a && b"),
        ("m.ts", "const f = (a: Map<string, X>) => a", None),
        ("m.js", "const s = 'a < b' + `c || d` // e > f", None),
        ("m.js", '/* a < b */ const it = "it\'s"', None),
        ("m.rb", "a < b", None),
    ],
)
def test_limits_in_other_languages(path, line, other):
    assert seen(path, f"\n{line}\n") == ([(2, other)] if other else [])


def test_only_new_tested_lines_count_and_defaults_come_first():
    before = "if a < b: pass\n"
    after = before + "if c < d: pass\nif e < f: pass\nx = g or 5\n"
    assert seen("m.py", after, before, untested=[3]) == [
        (4, "x = (5 if g is None else g)"),
        (2, "if c <= d: pass"),
    ]
    assert seen("test_m.py", after) == [] == twists([FileChange("m.py", b"a < b", None)], {})
    assert len(seen("m.py", "if a < b: pass\n" * 50)) == MAX_TRIES


def in_python(root, monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    code = "def total(price, count=None):\n    return price * (count or 1)\n"
    test = "from m import total\n\n\ndef test_total():\n    assert total(2, 3) == 6 and total(2) == 2\n"
    (root / "m.py").write_text("def total(price):\n    return price\n", encoding="utf-8")
    (root / "test_m.py").write_text("def test_old():\n    pass\n", encoding="utf-8")
    return code, test


async def unnoticed(root, changes, took=None):
    validator = WorkspaceValidator(root)
    report = await validator.validate_async(changes)
    assert report.status is ValidationStatus.PASSED, report.output
    if took is not None:  # A busy computer must not decide how long a try may take.
        report = replace(report, duration_seconds=took)
    known = dict(validator._seconds)
    found = await validator.unnoticed_async(changes, report)
    assert validator._seconds == known
    return [(twist.path, twist.line) for twist in found]


@needs_sandbox
async def test_a_default_nobody_decided_is_found_until_a_test_does(tmp_path, monkeypatch):
    code, test = in_python(tmp_path, monkeypatch)
    before = (tmp_path / "m.py").read_text(encoding="utf-8")
    changes = [change("m.py", code, before), change("test_m.py", test, "-")]
    assert await unnoticed(tmp_path, changes) == [("m.py", 2)]
    right = code.replace("(count or 1)", "(1 if count is None else count)")
    more = test + "\n\ndef test_none():\n    assert total(2, 0) == 0\n"
    changes = [change("m.py", right, before), change("test_m.py", more, "-")]
    assert await unnoticed(tmp_path, changes) == []


@needs_commands
@pytest.mark.skipif(not shutil.which("npm"), reason="npm is not installed")
async def test_a_javascript_default_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(validation, "TWIST_SECONDS", 120)
    monkeypatch.setattr(validation, "MAX_TWISTED_SECONDS", 120)
    (tmp_path / "package.json").write_text('{"scripts": {"test": "node p.test.js"}}')
    code = "module.exports = (one) => one.price * (one.quantity || 1)\n"
    test = "require('assert').equal(require('./p')({ price: 2 }), 2)\n"
    changes = [change("p.js", code), change("p.test.js", test)]
    assert await unnoticed(tmp_path, changes, took=15) == [("p.js", 1)]


@needs_sandbox
async def test_an_endless_loop_is_stopped_and_counts_as_noticed(tmp_path, monkeypatch):
    in_python(tmp_path, monkeypatch)
    code = "def count(n):\n    while n > 0:\n        n -= 1 if n else 0\n    return n\n"
    test = "from m import count\n\n\ndef test_count():\n    assert count(3) == 0\n"
    assert await unnoticed(tmp_path, [change("m.py", code), change("test_m.py", test)]) == []


async def test_slow_tests_are_not_repeated(tmp_path, monkeypatch):
    validator = WorkspaceValidator(tmp_path)
    monkeypatch.setattr(validator, "validate", lambda *_args, **_options: pytest.fail("ran"))
    report = validation.ValidationReport(ValidationStatus.PASSED, duration_seconds=6.0)
    assert await validator.unnoticed_async([change("m.py", "if a < b: pass\n")], report) == []


@needs_sandbox
@pytest.mark.parametrize("own_copy", [False, True])
async def test_the_model_is_asked_once(tmp_path, monkeypatch, own_copy):
    root = tmp_path / "project"
    root.mkdir()
    code, test = in_python(root, monkeypatch)
    replies = [
        call("write_file", path="m.py", content=code),
        call("write_file", path="test_m.py", content=test),
        "Done.",
        "It is fine as it is.",
    ]
    replies.insert(0, call("read_file", path="m.py"))
    replies.insert(1, call("read_file", path="test_m.py"))
    if own_copy:
        executor, gateway = make_executor(root, *replies, validator=WorkspaceValidator(root))
        assert await executor.execute_autonomous_task("Count", "Autonomous")
    else:
        agent, gateway, _events = make(root, *replies, answers=[YES] * 2, validate=True)
        await agent.run("Count", model=MODEL, mode="auto")
    asked = [
        message.content
        for message in gateway.requests[-1].messages
        if "turned around" in str(message.content)
    ]
    assert len(asked) == 1 and "m.py:2: `return price * (count or 1)`" in asked[0]
