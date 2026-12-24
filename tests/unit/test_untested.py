"""New lines that no test runs are named, and nothing is claimed without knowing."""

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
