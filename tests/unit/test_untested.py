"""New lines that no test runs are named, and nothing is claimed without knowing."""

import json
import shutil
import sys

import pytest

from anka.execution.changes import FileChange
from anka.execution.untested import new_statements, places
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.unit.test_agent import needs_sandbox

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


@needs_sandbox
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


@needs_sandbox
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


@needs_sandbox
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
