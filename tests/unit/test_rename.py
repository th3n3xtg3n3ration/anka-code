# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Renaming in all files at once, without touching what the user would not expect."""

import os
import subprocess

import pytest

from anka.agent import Decision
from anka.agent.hooks import Hooks
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

FILES = {
    "a.py": "def calc(x):\n    return x\n\n\ndef recalc():\n    return calc(1)\n",
    "b.js": "// calc is in a.py\nconst name = 'a.calc', $calc = 1\r\n",
    "sub/c.py": "from a import calc as c\n",
    "README.md": "Use calc.\n",
    ".env": "calc=1\n",
}
RENAME = call("rename_symbol", old="calc", new="total")


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    for name, text in FILES.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(text.encode())
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder


def contents(root):
    return {name: (root / name).read_bytes().decode() for name in FILES}


async def rename(root, *calls, mode="auto", **options):
    agent, gateway, events = make(root, list(calls) or RENAME, "Done.", **options)
    report = await agent.run("rename", model=MODEL, mode=mode)
    return agent, gateway.results()[0] if len(gateway.requests) > 1 else "", events, report


async def test_all_code_changes_and_the_rest_is_named(root):
    agent, result, _events, report = await rename(root)
    now = contents(root)
    assert now["a.py"] == "def total(x):\n    return x\n\n\ndef recalc():\n    return total(1)\n"
    assert now["b.js"].startswith("// total is") and "'a.total', $calc = 1\r\n" in now["b.js"]
    assert now["sub/c.py"] == "from a import total as c\n"
    assert now["README.md"] == FILES["README.md"] and now[".env"] == FILES[".env"]
    assert "in 3 files" in result and "a.py:6: return total(1)" in result
    assert "README.md:1: Use calc." in result and ".env" not in result
    assert sorted(report.changed) == ["a.py", "b.js", "sub/c.py"]


@pytest.mark.parametrize(
    "arguments, why",
    [
        ({"new": "recalc"}, "exists already"),
        ({"new": "a.b"}, "without dots"),
        ({"old": "nothing"}, "defined 0 times"),
    ],
)
async def test_unclear_renames_change_nothing(root, arguments, why):
    given = {"old": "calc", "new": "total", **arguments}
    _agent, result, _events, _report = await rename(root, call("rename_symbol", **given))
    assert why in result and contents(root) == FILES


async def test_a_name_with_two_meanings_needs_a_limit(root):
    (root / "z.py").write_text("def calc():\n    pass\n", encoding="utf-8")
    limited = call("rename_symbol", old="calc", new="total", files="z.py")
    agent, gateway, _events = make(root, RENAME, limited, "Done.")
    await agent.run("rename", model=MODEL, mode="auto")
    assert "defined 2 times" in gateway.results()[0] and contents(root) == FILES
    assert "def total" in (root / "z.py").read_text(encoding="utf-8")


async def test_the_user_sees_each_file_and_can_stop(root):
    answers = [Decision(True), Decision(False)]
    _agent, _result, events, _report = await rename(root, mode="ask", answers=answers)
    assert [item.change.path for item in events.asked] == ["a.py", "b.js"]
    assert contents(root)["b.js"] == FILES["b.js"]


@pytest.mark.parametrize("mode", ["plan"])
async def test_planning_changes_nothing(root, mode):
    _agent, result, _events, _report = await rename(root, mode=mode)
    assert "cannot be changed" in result and contents(root) == FILES


async def test_hooks_for_edits_guard_renames_too(root):
    hooks = Hooks(
        before_tool={"edit_file": "grep -q 'sub/c.py' && { echo hands off; exit 2; } || exit 0"}
    )
    _agent, result, _events, _report = await rename(root, hooks=hooks)
    assert "sub/c.py was left out" in result and "hands off" in result
    assert contents(root)["sub/c.py"] == FILES["sub/c.py"] and "total" in contents(root)["a.py"]


async def test_seeing_some_lines_is_not_reading_a_file(root):
    overwrite = call("write_file", path="a.py", content="x\n")
    agent, gateway, _events = make(root, RENAME, overwrite, "Done.")
    await agent.run("rename", model=MODEL, mode="auto")
    assert "read it first" in gateway.results()[1]


async def test_no_file_is_missed_however_many_there_are(root):
    for number in range(2_100):
        (root / f"f{number}.py").write_text("", encoding="utf-8")
    (root / "z.py").write_text("from a import calc\n", encoding="utf-8")
    await rename(root)
    assert (root / "z.py").read_text(encoding="utf-8") == "from a import total\n"
    (root / "zz.py").write_text("fresh = 1\n", encoding="utf-8")
    _agent, result, _events, _report = await rename(
        root, call("rename_symbol", old="total", new="fresh")
    )
    assert "exists already" in result


async def test_files_that_cannot_be_read_are_named(root):
    (root / "old.py").write_bytes("from a import calc  # é\n".encode("latin-1"))
    (root / "mixed.py").write_bytes(b"import a\r\na.calc(1)\nx = 1\n")
    _agent, result, _events, _report = await rename(root)
    assert "old.py may still have the old name: it is not UTF-8" in result
    assert "list is complete" not in result
    assert (root / "mixed.py").read_bytes() == b"import a\r\na.total(1)\nx = 1\n"


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs folder permissions")
async def test_a_file_that_cannot_be_written_is_named_and_undo_still_works(root):
    (root / "sub").chmod(0o500)
    try:
        agent, result, _events, _report = await rename(root)
    finally:
        (root / "sub").chmod(0o700)
    assert "sub/c.py still has the old name" in result and "in 2 files" in result
    agent.checkpoints.undo()
    assert contents(root) == FILES
