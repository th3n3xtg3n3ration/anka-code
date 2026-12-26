# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests that a change affects run first; a change still passes only with the whole suite."""

import asyncio
import shutil
import sys
import time
from types import SimpleNamespace

import pytest

from anka.execution import affected, validation
from anka.execution.affected import GO, PYTEST, ProjectTests, seconds_allowed
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox
from tests.unit.test_unattended import make as make_executor

PASSED, FAILED = ValidationStatus.PASSED, ValidationStatus.FAILED
TEST_A = "from shop.a import a\n\n\ndef test_a():\n    assert a() == 1\n"
FILES = {
    "shop/__init__.py": "",
    "shop/a.py": "def a():\n    return 1\n",
    "shop/b.py": "from .a import a\n\n\ndef b():\n    return a()\n",
    "tests/test_a.py": TEST_A,
    "tests/test_b.py": "from shop import b\n\n\ndef test_b():\n    assert b.b()\n",
    **{f"tests/test_{n}.py": "def test_it():\n    pass\n" for n in "cdefg"},
    # Uses the module in a way that no import line shows.
    "tests/test_z.py": "import importlib\n\n\ndef test_z():\n"
    "    assert importlib.import_module('shop.a').a() < 5\n",
}


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def change(path, text, before=""):
    return FileChange(path, before.encode(), None if text is None else text.encode())


def a_returns(value):
    return [change("shop/a.py", f"def a():\n    return {value}\n")]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    write(tmp_path / "project", FILES)
    return tmp_path / "project"


@pytest.fixture
def ran(monkeypatch):
    """Note which runs took place: only the affected tests, or all of them."""
    runs = []
    original = validation.run_isolated

    def note(argv, *args, **options):
        only = "anka_affected" in argv or (argv[0] == "go" and "./..." not in argv)
        runs.append("affected" if only else "all")
        return original(argv, *args, **options)

    monkeypatch.setattr(validation, "run_isolated", note)
    return runs


def slow(root, label=PYTEST, seconds=100.0, **options):
    """A validator that knows that all tests take long."""
    validator = WorkspaceValidator(root, **options)
    validator._seconds[label] = seconds
    return validator


# Which tests ------------------------------------------------------------


def test_changed_tests_and_direct_and_indirect_users_are_affected(root):
    def tests(path, text="x = 1\n"):
        return ProjectTests(root, {path: text and text.encode()}, []).affected(PYTEST)

    assert tests("shop/a.py") == ["tests/test_a.py", "tests/test_b.py"]
    assert tests("shop/b.py") == tests("tests/test_b.py") == ["tests/test_b.py"]
    assert tests("shop/a.py", None) == ["tests/test_a.py", "tests/test_b.py"]
    assert tests("tests/test_b.py", None) == [] == tests("README.md") == tests("pyproject.toml")
    # The new content decides, not what is on disk.
    assert tests("tests/test_new.py", "from shop import a") == ["tests/test_new.py"]
    in_place = ProjectTests(root, {}, ["shop/a.py"])
    assert in_place.affected(PYTEST) == ["tests/test_a.py", "tests/test_b.py"]


def test_nothing_is_chosen_when_most_tests_are_affected(root):
    write(root, {f"tests/test_{n}.py": TEST_A for n in "cdef"})
    assert ProjectTests(root, {"shop/a.py": b""}, []).affected(PYTEST) == []


def test_tests_run_in_advance_only_where_it_pays_off():
    assert seconds_allowed(None, 49, 300) == 0 == seconds_allowed(3.0, 500, 300)
    assert seconds_allowed(None, 50, 300) == 30 and seconds_allowed(40.0, 5, 300) == 20
    assert seconds_allowed(900.0, 5, 300) == 60 and seconds_allowed(900.0, 5, 10) == 10


def test_go_packages_that_a_whole_run_leaves_out_are_never_chosen(tmp_path):
    names = ["a", "b", "c", "d", "testdata/x", "_old", "sub/deep", "with space"]
    write(tmp_path, {"go.mod": "", "sub/go.mod": "", "a_test.go": ""})
    write(tmp_path, {f"{name}/x_test.go": "" for name in names})
    tests = ProjectTests(tmp_path, {f"{name}/x.go": b"" for name in [*names[1:2], *names[4:]]}, [])
    assert tests.all[GO] == {".", "./a", "./b", "./c", "./d"}
    assert tests.affected(GO) == ["./b"]


# What a run means -------------------------------------------------------


@needs_sandbox
def test_a_failing_affected_test_is_reported_without_the_others(root, ran):
    report = slow(root).validate(a_returns(2))
    assert report.status is FAILED and report.affected_only
    # The second run made sure that they passed before.
    assert ran == ["affected", "affected"]
    assert report.commands == ["pytest on 2 affected test files"]
    assert report.reason == "pytest on 2 affected test files exited with code 1"
    assert "test_a" in report.output and "Only tests that the change affects" not in report.output
    assert "Only tests that the change affects ran" in report.failure_excerpt


@needs_sandbox
def test_a_failure_that_only_the_whole_suite_sees_is_reported(root, ran):
    write(root, {"tests/test_a.py": TEST_A.replace("== 1", "> 0")})
    report = slow(root).validate(a_returns(9))
    assert report.status is FAILED and not report.affected_only
    assert ran == ["affected", "all"]
    assert "test_z" in report.output and report.commands == ["pytest"]


@needs_sandbox
def test_only_the_whole_suite_lets_a_change_pass(root, ran):
    report = slow(root).validate(a_returns(1))
    assert (report.status, report.commands, ran) == (PASSED, ["pytest"], ["affected", "all"])
    assert "8 passed" in report.output


@needs_sandbox
def test_small_or_fast_projects_get_no_extra_run(root, ran):
    validator = WorkspaceValidator(root)
    for _ in range(2):  # First nothing is known, then that it is quick.
        assert validator.validate(a_returns(1)).status is PASSED
    assert 0 < validator._seconds[PYTEST] < affected.SLOW_SECONDS
    # Neither do runs without a change, or commands the user chose.
    assert slow(root).validate([]).status is PASSED
    chosen = slow(root, commands=[f"{sys.executable} -m pytest -q tests/test_c.py"])
    assert chosen.validate(a_returns(1)).status is PASSED
    assert ran == ["all"] * 4


@needs_sandbox
def test_a_quick_failure_does_not_make_a_suite_fast(root):
    validator = WorkspaceValidator(root)
    assert validator.validate(a_returns(2)).status is FAILED
    assert not validator._seconds
    validator = slow(root)
    validator.validate(a_returns(9))
    assert validator._seconds == {PYTEST: 100.0}


@needs_sandbox
@pytest.mark.parametrize(
    "files",
    [
        # The first run finds nothing to collect (exit code 5).
        {"pytest.ini": "[pytest]\npython_files = test_[c-z].py\n"},
        # What the settings exclude must not run just because it is affected.
        {
            "pytest.ini": "[pytest]\ntestpaths = tests\n",
            "extra/test_x.py": "import shop.a\n\n\ndef test_x():\n    assert 0\n",
        },
        # A plugin's complaint about the selection is no failed test.
        {
            "conftest.py": "def pytest_sessionfinish(session):\n"
            "    if session.testscollected < 8:\n        session.exitstatus = 1\n"
        },
        # Wrong usage (exit code 4).
        {
            "conftest.py": "import sys\n\nimport pytest\n\nif 'anka_affected' in sys.modules:\n"
            "    raise pytest.UsageError('no')\n"
        },
    ],
)
def test_a_first_run_that_says_nothing_falls_through(root, ran, files):
    write(root, files)
    report = slow(root).validate(a_returns(1))
    assert report.status is PASSED, report.output
    assert ran[0] == "affected" and ran[-1] == "all"


@needs_sandbox
def test_tests_that_need_the_others_are_not_run_alone_again(root, ran):
    write(
        root,
        {
            "tests/test_0.py": "import sys\n\n\ndef test_0():\n    sys.ready = True\n",
            "tests/test_a.py": TEST_A + "    import sys\n\n    assert sys.ready\n",
        },
    )
    validator = slow(root)
    assert validator.validate(a_returns(1)).status is PASSED
    assert ran == ["affected", "affected", "all"]
    validator._seconds[PYTEST] = 100.0
    assert validator.validate(a_returns(1)).status is PASSED
    assert ran[3:] == ["all"]


@needs_sandbox
def test_the_first_run_leaves_nothing_behind(root):
    write(root, {"tests/test_a.py": TEST_A + "    open('made', 'x').close()\n"})
    assert slow(root).validate(a_returns(1)).status is PASSED
    assert not (root / "made").exists()


@needs_sandbox
def test_unusual_file_names(root, ran):
    write(root, {"-dir/test_ a.py": TEST_A, "-dir/-x_test.py": TEST_A})
    tests = [change(path, TEST_A + "    assert 0\n") for path in ("-dir/test_ a.py",)]
    report = slow(root).validate(tests)
    assert report.affected_only and "1 failed" in report.output
    assert ran == ["affected", "affected"]


@needs_sandbox
def test_affected_tests_that_hang_leave_the_verdict_to_all(root, ran):
    hangs = "import sys, time\n\nif 'anka_affected' in sys.modules:\n    time.sleep(60)\n"
    write(root, {"tests/test_a.py": hangs + TEST_A})
    started = time.monotonic()
    report = slow(root, seconds=10.0).validate(a_returns(1))  # Half of that at most.
    assert report.status is PASSED and ran == ["affected", "all"]
    assert time.monotonic() - started < 30


@needs_sandbox
async def test_cancelling_stops_the_first_run_and_starts_no_other(root, ran):
    write(root, {"tests/test_a.py": TEST_A + "    import time\n\n    time.sleep(60)\n"})
    validator = slow(root)
    task = asyncio.ensure_future(validator.validate_async(a_returns(1)))
    while not ran:
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Whatever comes next must not wake the old run up.
    validator._cancelled = type(validator._cancelled)()
    await asyncio.sleep(1)
    assert ran == ["affected"]


@needs_sandbox
async def test_lines_are_followed_through_all_tests_only(root, ran):
    changes = [change("shop/a.py", "def a():\n    return 1\n\n\ndef new():\n    return 2\n")]
    validator = slow(root)
    report = await validator.validate_async(changes)
    known = dict(validator._seconds)
    ran.clear()
    assert await validator.untested_async(changes, report) == {"shop/a.py": [6]}
    # A followed run is slower than usual, so its time does not count.
    assert ran == ["all"] and validator._seconds == known


@needs_commands
def test_affected_go_packages_run_first(tmp_path, ran, monkeypatch):
    if shutil.which("go") is None:
        pytest.skip("go is not installed")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "project"
    test = (
        'import "testing"\n\nfunc TestF(t *testing.T) {\n\tif F() != 1 {\n\t\tt.Fatal()\n\t}\n}\n'
    )
    write(root, {"go.mod": "module x\n\ngo 1.21\n"})
    for name in "abc":
        write(root, {f"{name}/f.go": f"package {name}\n\nfunc F() int {{ return 1 }}\n"})
        write(root, {f"{name}/f_test.go": f"package {name}\n\n{test}"})
    wrong = [change("b/f.go", "package b\n\nfunc F() int { return 2 }\n")]
    report = slow(root, GO).validate(wrong)
    assert report.affected_only and report.commands == ["go test on 1 affected package"]
    assert "x/b" in report.output and "x/a" not in report.output
    broken = slow(root, GO).validate([change("b/f.go", "package b\n\nfunc F() int {\n")])
    assert broken.affected_only
    ran.clear()
    right = slow(root, GO).validate(
        [change("b/f.go", "package b\n\nfunc F() int { return 0+1 }\n")]
    )
    assert right.status is PASSED and ran == ["affected", "all"]


# In a conversation ------------------------------------------------------


@needs_sandbox
@pytest.mark.parametrize("broken_before", [False, True])
async def test_the_model_repairs_what_affected_tests_show(root, ran, broken_before):
    if broken_before:
        write(root, {"tests/test_c.py": "def test_c():\n    assert 0\n"})
    wrong = call("write_file", path="shop/a.py", content="def a():\n    return 2\n")
    right = call("write_file", path="shop/a.py", content="def a():\n    return 3 - 2\n")
    read = call("read_file", path="shop/a.py")
    agent, gateway, events = make(root, read, wrong, "Done.", right, "Really done.", validate=True)
    agent.validator._seconds[PYTEST] = 100.0
    await agent.run("change it", model=MODEL, mode="auto")
    first, last = events.reports
    assert first.affected_only and "[Only tests" in gateway.requests[3].messages[-1].content
    # Whether all tests passed before is asked once it matters.
    expected = ValidationStatus.NOT_RUN if broken_before else PASSED
    assert last.status is expected, last.output
    assert ran[:4] == ["affected", "affected", "affected", "all"]
    if broken_before:
        assert "already failed before" in last.reason


@needs_sandbox
@pytest.mark.parametrize("broken_before", [False, True])
async def test_an_unattended_task_repairs_what_affected_tests_show(root, ran, broken_before):
    if broken_before:
        write(root, {"tests/test_c.py": "def test_c():\n    assert 0\n"})
    wrong = call("write_file", path="shop/a.py", content="def a():\n    return 2\n")
    right = call("write_file", path="shop/a.py", content="def a():\n    return 3 - 2\n")
    read = call("read_file", path="shop/a.py")
    executor, gateway = make_executor(root, read, wrong, "Done.", right, "Now.", "Still.", "No.")
    executor.validator._seconds[PYTEST] = 100.0
    done = await executor.execute_autonomous_task("change it", approval_mode="Autonomous")
    outcome = executor.last_outcome
    assert "[Only tests" in gateway.requests[3].messages[-1].content
    assert done is not broken_before and not outcome.validation.affected_only
    # Only a failure of the whole suite leads to a run of all tests on the old code.
    assert ran[:4] == ["affected", "affected", "affected", "all"]
    if broken_before:
        assert "also fail without this change" in outcome.validation.reason
        assert "return 1" in (root / "shop/a.py").read_text(encoding="utf-8")


@needs_sandbox
async def test_all_tests_decide_when_nobody_repairs_any_more(root, ran):
    report = await slow(root).validate_async(a_returns(2), whole=True)
    assert report.status is FAILED and not report.affected_only and ran == ["all"]


def test_a_windows_path_in_a_configured_command_keeps_its_backslashes(monkeypatch):
    monkeypatch.setattr(validation, "os", SimpleNamespace(name="nt"))
    command = r'venv\Scripts\python.exe "C:\My Tests\run.py" -k "a b" #1'
    assert validation.split_command(command) == [
        r"venv\Scripts\python.exe",
        r"C:\My Tests\run.py",
        "-k",
        "a b",
        "#1",
    ]
