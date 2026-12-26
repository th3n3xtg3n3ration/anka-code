# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""New lines that no test runs are named, and nothing is claimed without knowing."""

import json
import os
import shutil
import sys
import time

import pytest

from anka.execution import validation
from anka.execution.changes import FileChange
from anka.execution.untested import LineTrace, new_lines, new_statements, not_run, places
from anka.execution.untested_ranges import lines_not_run
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.unit.test_agent import needs_commands, needs_sandbox

NEW = '''"""Doc."""
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import json


def sign(
    x: int,
) -> int:
    """Doc."""
    kind: str
    if x > 0:
        return 1
    elif x < -100:
        print(
            "far",
        )
        return -1
    try:
        for _ in range(2):
            pass
    except ValueError:
        return 7
    else:
        x = 0
    return x


def odd():  # pragma: no cover
    return 1


if __name__ == "__main__":
    print(sign(int(sys.argv[1])))
'''


def change(text, before=None, path="m.py"):
    return FileChange(path, before and before.encode(), text.encode())


async def untested(root, changes, **options):
    validator = WorkspaceValidator(root, **options)
    report = await validator.validate_async(changes)
    assert report.status is ValidationStatus.PASSED, report.output
    return await validator.untested_async(changes, report)


@pytest.fixture
def root(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    return folder


@needs_sandbox
async def test_branches_that_no_test_takes_are_named(root):
    (root / "test_m.py").write_text(
        "from m import sign\n\n\ndef test_sign():\n    assert sign(2) == 1 and sign(-2) == 0\n",
        encoding="utf-8",
    )
    found = await untested(root, [change(NEW)])
    # Neither docstrings, declarations, marked code, nor what only runs as a program.
    assert found == {"m.py": [17, 20, 25]}
    assert not list(root.glob("*lines*"))


@needs_sandbox
async def test_programs_and_threads_that_tests_start_count(root):
    (root / "test_m.py").write_text(
        "import subprocess, sys, threading\nimport m\n\n\ndef test_all():\n"
        "    subprocess.run([sys.executable, '-c', 'import os, m; m.a(); os._exit(0)'])\n"
        "    thread = threading.Thread(target=m.b)\n    thread.start()\n    thread.join()\n",
        encoding="utf-8",
    )
    code = "def a():\n    return 1\n\n\ndef b():\n    return 2\n\n\ndef c():\n    return 3\n"
    assert await untested(root, [change(code)]) == {"m.py": [10]}


@needs_sandbox
@pytest.mark.parametrize(
    "disturbance",
    ["import sys; sys.settrace(None)", "import sys; sys.settrace(lambda *_: None)"],
)
async def test_a_trace_that_was_cut_off_says_nothing(root, disturbance):
    (root / "test_m.py").write_text(
        f"import m\n\n\ndef test_a():\n    {disturbance}\n    m.a()\n", encoding="utf-8"
    )
    code = "def a():\n    return 1\n"
    assert await untested(root, [change(code)]) is None
    # Without pytest nobody can tell.
    assert await untested(root, [change(code)], commands=["python3 -c 'import m'"]) is None


def test_only_new_statements_count():
    before = "a = 1\nb = 2\n\n\ndef f():\n    return [\n        1,\n        2,\n    ]\n"
    after = before.replace("        2,", "        3,").replace("a = 1\n", "a = 1\n# Note.\n")
    assert new_statements(change(after, before)) == [(7, 10)]
    assert new_statements(change("def f(:\n")) == []


def test_a_new_name_is_no_new_behavior():
    before = "from a import calc\n\n\ndef f(x):\n    return calc(x)\n"
    after = before.replace("calc", "total")
    assert new_statements(change(after, before)) == []
    assert new_statements(change(after.replace("(x)\n", "(x) + 1\n"), before)) == [(5, 5)]
    # Both names were there before, so this one is a change.
    both = "def f(a, b):\n    return a\n"
    assert new_statements(change(both.replace("return a", "return b"), both)) == [(2, 2)]


def test_places_are_short():
    assert places({"a.py": [3, 7, 8, 9], "b.py": [1]}) == "a.py:3, 7-9; b.py:1"
    assert places({"a.py": [1, 3, 5]}, limit=2) == "a.py:1, 3, +1"


needs_node = pytest.mark.skipif(shutil.which("npm") is None, reason="no npm")
needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="no Go")
SCRIPT = """// ünï 🦅
/* not
   code */
export function f(x) {
  if (x > 1) {
    return 1
  } else {
    // Why.
    x = '🦅'
  }
  return x
}
export const g = () => {
  return 7
}
"""


def javascript(root, test, command="node --test"):
    (root / "package.json").write_text(
        json.dumps({"type": "module", "scripts": {"test": command}}), encoding="utf-8"
    )
    (root / "a.test.js").write_text(test, encoding="utf-8")


@needs_commands
@needs_node
async def test_javascript_is_followed_by_node(root):
    javascript(
        root,
        "import test from 'node:test'\nimport { f } from './a.js'\ntest('f', () => { f(2) })\n",
    )
    assert await untested(root, [change(SCRIPT, path="a.js")]) == {"a.js": [9, 11, 14]}
    # Another process counts as well.
    javascript(
        root,
        "import test from 'node:test'\nimport { execFileSync } from 'node:child_process'\n"
        "import { f } from './a.js'\ntest('f', () => {\n  f(2)\n  execFileSync(process.execPath, "
        "['--input-type=module', '-e', 'import { f, g } from \"./a.js\"; f(0); g()'])\n})\n",
    )
    assert await untested(root, [change(SCRIPT, path="a.js")]) == {}


@needs_commands
@needs_node
async def test_compiled_or_unused_javascript_is_not_judged(root):
    compiled = (
        "import test from 'node:test'\nimport fs from 'node:fs'\nimport vm from 'node:vm'\n"
        "const code = fs.readFileSync('a.js', 'utf8').replaceAll('export ', '')\n"
        "test('f', () => { vm.runInThisContext(code, { filename: fs.realpathSync('a.js') }) })\n"
    )
    javascript(root, compiled)
    assert await untested(root, [change(SCRIPT, path="a.js")]) is None
    javascript(root, "import test from 'node:test'\ntest('f', () => {})\n")
    assert await untested(root, [change(SCRIPT, path="a.js")]) is None


GO = """package a

// Größe says how large x is.
func Size(x int) string {
	if x > 9 {
		return "groß"
	} else if x > 5 {
		return "mid"
	}
	switch x {
	case 1:
		return "one"
	}
	return "small"
}
"""


@needs_commands
@needs_go
async def test_go_is_followed_across_packages(root):
    (root / "go.mod").write_text("module example.com/x\n\ngo 1.21\n", encoding="utf-8")
    (root / "b").mkdir()
    for folder, package, prefix, value in (("a", "a", "", "10"), ("b", "b", "a.", "0")):
        (root / folder).mkdir(exist_ok=True)
        imports = '\nimport "example.com/x/a"\n' if prefix else ""
        (root / folder / f"{package}_test.go").write_text(
            f'package {package}\n\nimport "testing"\n{imports}\n'
            f"func TestSize(t *testing.T) {{ {prefix}Size({value}) }}\n",
            encoding="utf-8",
        )
    assert await untested(root, [change(GO, path="a/a.go")]) == {"a/a.go": [8, 12]}


@pytest.mark.skipif(os.name == "nt", reason="named pipes")
def test_records_the_tests_replaced_neither_crash_nor_block(tmp_path):
    def trace(name, path="m.py"):
        item = change("x = 1\n", "y = 2\n", path)
        return LineTrace(tmp_path / name, tmp_path, [item])

    deep = trace("deep")
    (deep.folder / "out").write_text("[" * 200_000)
    pipe = trace("pipe")
    os.mkfifo(pipe.folder / "out")
    assert deep.untested() is None and pipe.untested() is None
    (tmp_path / "go.mod").write_text("module x\n")
    go = trace("go", "m.go")
    (go.folder / "go").write_text("mode: set\nx/m.go:999.1,1.2 1 0\nx/m.go:0.1,1.2 1 0\n")
    assert go.untested() is None
    for number, start in enumerate(["-5", "Infinity", "1e400"]):
        node = trace(f"node{number}", "m.js")
        (node.folder / "node").mkdir()
        parts = f'{{"startOffset":0,"endOffset":6,"count":1}},{{"startOffset":{start},"endOffset":3,"count":0}}'
        place = (tmp_path / "m.js").as_uri()
        record = f'{{"result":[{{"url":"{place}","functions":[{{"ranges":[{parts}]}}]}}]}}'
        (node.folder / "node" / "a.json").write_text(record)
        node.untested()


def test_lines_are_counted_as_python_does():
    before = "a = 1\f\nb = 2\f\nc = 3\n"
    assert new_lines(change(before + "d = 4\n", before)) == {4}
    text = "def f(x):\n    while True:\n        if x: return 5\n        x = 1\n"
    assert not_run(change(text), {1, 4}) == [3]


def test_a_very_long_file_is_compared_quickly():
    lines = ["" if n % 4 == 0 else f"x{n % 50} = {n % 7}" for n in range(12_000)]
    after = [f"new{n} = 1" if n % 60 == 1 else line for n, line in enumerate(lines)]
    started = time.monotonic()
    new = new_lines(change("\n".join(after), "\n".join(lines)))
    assert {n + 1 for n in range(12_000) if n % 60 == 1} <= new
    assert time.monotonic() - started < 20


def test_a_pattern_is_no_comment():
    text = "const g = 'src/**/*.js'\n/* a\n b */ const h = 1\nrun(h)\n"
    assert lines_not_run(text, {1, 4}, [[(0, len(text), False)]], "utf-16-le") == [1, 4]


@needs_sandbox
@pytest.mark.parametrize("flags, known", [("[]", True), ("['-I']", False)])
async def test_a_python_that_cannot_be_followed_makes_no_claims(root, flags, known):
    (root / "test_m.py").write_text(
        "import subprocess, sys\nimport m\n\n\ndef test_m():\n"
        f"    subprocess.run([sys.executable, *{flags}, 'm.py'], check=True)\n",
        encoding="utf-8",
    )
    text = "import sys\n\n\ndef f():\n    return 1\n\n\nif len(sys.argv) > 5:\n    f()\n"
    result = await untested(root, [change(text)])
    assert result == ({"m.py": [5, 9]} if known else None)


@needs_sandbox
async def test_a_slow_second_run_costs_nothing_but_the_answer(root, monkeypatch):
    (root / "test_m.py").write_text(
        "import sys, time\nimport m\n\n\ndef test_m():\n"
        "    if 'anka_lines' in sys.modules:\n        time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(validation, "TRACE_SECONDS", 3.0)
    started = time.monotonic()
    assert await untested(root, [change("x = 1\n")]) is None
    assert time.monotonic() - started < 40
