"""`anka watch`: what counts as a save, what runs then, and what it may cost."""

import ast
import asyncio
import importlib
import os
import signal
import subprocess
import sys
import threading
import time
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.cli import language, watch
from anka.cli.ui.keys import ENTER
from anka.cli.ui.screen import plain
from anka.cli.watch import RUN_ALL, Watcher, fix_request
from anka.execution import watching
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.execution.watching import ProjectFiles
from tests.scripted import ScriptedGateway
from tests.unit.test_affected_first import root as shop  # noqa: F401
from tests.unit.test_agent import needs_commands
from tests.unit.test_unattended import (  # noqa: F401
    FIX,
    FIXED,
    OLD,
    ScriptedValidator,
    needs_sandbox,
    project,
)

# The package has a function of the same name.
main = importlib.import_module("anka.cli.main")
PASSED, FAILED, NOT_RUN = (
    ValidationStatus.PASSED,
    ValidationStatus.FAILED,
    ValidationStatus.NOT_RUN,
)


# What was saved ---------------------------------------------------------


@pytest.fixture(params=["git", "plain"])
def folder(request, tmp_path):
    folder = tmp_path / "watched"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.py").write_text("a", encoding="utf-8")
    (folder / "sub/b.py").write_text("b", encoding="utf-8")
    if request.param == "git":
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        (folder / ".gitignore").write_text("*.log\nbuild/\n", encoding="utf-8")
    return folder


def test_saved_new_and_deleted_files_are_noticed_once(folder):
    files = ProjectFiles(folder)
    assert files.changed() == set()
    (folder / "a.py").write_text("changed", encoding="utf-8")
    (folder / "sub/new.py").write_text("", encoding="utf-8")
    assert files.changed() == {"a.py", "sub/new.py"}
    assert files.changed() == set()
    (folder / "a.py").unlink()
    (folder / "sub/new.py").rename(folder / "sub/other.py")
    assert files.changed() == {"a.py", "sub/new.py", "sub/other.py"}


def test_a_file_that_replaces_another_with_the_same_time_and_size_is_noticed(folder):
    files = ProjectFiles(folder)
    info = (folder / "a.py").stat()
    (folder / "sub/tmp").write_text("x", encoding="utf-8")
    os.utime(folder / "sub/tmp", ns=(info.st_atime_ns, info.st_mtime_ns))
    os.replace(folder / "sub/tmp", folder / "a.py")
    assert files.changed() == {"a.py"}


def test_files_of_caches_and_editors_do_not_count(folder):
    files = ProjectFiles(folder)
    for name in ("__pycache__/a.pyc", ".anka/x", ".git/x", "node_modules/m/i.js", "sub/.venv/x"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("x", encoding="utf-8")
    for name in (".a.py.swp", "a.py~", "4913", "sub/.#b.py", "#a.py#", ".DS_Store"):
        (folder / name).write_text("x", encoding="utf-8")
    assert files.changed() == set()


def test_what_git_ignores_does_not_count_until_the_rules_change(folder):
    if not (folder / ".git").exists():
        pytest.skip("only Git has rules")
    files = ProjectFiles(folder)
    (folder / "build").mkdir()
    (folder / "build/x.py").write_text("x", encoding="utf-8")
    (folder / "x.log").write_text("x", encoding="utf-8")
    assert files.changed() == set()
    (folder / ".gitignore").write_text("build/\n", encoding="utf-8")
    assert files.changed() == {".gitignore", "x.log"}


def test_the_first_file_of_a_new_folder_is_found_with_the_next_listing(folder, monkeypatch):
    monkeypatch.setattr(watching, "LIST_SECONDS", 0.0)
    monkeypatch.setattr(watching, "LIST_FACTOR", 0)
    files = ProjectFiles(folder)
    (folder / "new/deep").mkdir(parents=True)
    assert files.changed() == set()
    (folder / "new/deep/c.py").write_text("c", encoding="utf-8")
    assert files.changed() == {"new/deep/c.py"}


def test_large_projects_are_looked_at_less_often(folder):
    files = ProjectFiles(folder)
    files.seconds = 0.0001
    assert files.pause == watching.MIN_PAUSE
    files.seconds = 0.05
    assert files.pause == pytest.approx(2.0)
    files.seconds = 9.0
    assert files.pause == watching.MAX_PAUSE


# Which tests run --------------------------------------------------------


@needs_sandbox
async def test_only_affected_tests_run_and_say_so(shop):  # noqa: F811
    validator = WorkspaceValidator(shop)
    report = await validator.current_async(["shop/b.py"])
    assert (report.status, report.affected_only) == (PASSED, True)
    assert report.commands == ["pytest on 1 affected test file"] and "1 passed" in report.output
    (shop / "shop/b.py").write_text("def b():\n    return 0\n", encoding="utf-8")
    report = await validator.current_async(["shop/b.py"])
    assert report.status is FAILED and "test_b" in report.output
    # Any test may depend on these; a deleted test leaves nothing to run.
    for paths in (["data.json"], ["shop/b.py", "pyproject.toml"], ["conftest.py"], ["x_test.py"]):
        assert await validator.current_async(paths) is None
    chosen = WorkspaceValidator(shop, ["make test"])
    assert await chosen.current_async(["shop/b.py"]) is None


@needs_sandbox
async def test_affected_files_without_a_test_are_no_success(shop):  # noqa: F811
    (shop / "tests/test_b.py").write_text("from shop import b\n", encoding="utf-8")
    assert await WorkspaceValidator(shop).current_async(["shop/b.py"]) is None


@needs_sandbox
@pytest.mark.parametrize("broken", ["loaded by name", "far away", "exits"])
async def test_what_may_miss_a_failure_is_no_success(shop, broken):  # noqa: F811
    saved = ["shop/b.py"]
    if broken == "loaded by name":
        (shop / "shop/plug.py").write_text("X = 0\n", encoding="utf-8")
        saved.append("shop/plug.py")
    elif broken == "far away":
        for number, before in enumerate(["b", "m0", "m1", "m2", "m3"]):
            text = f"from shop import {before}\n"
            (shop / f"shop/m{number}.py").write_text(text, encoding="utf-8")
        text = "from shop import m4\ndef test_far():\n    assert 0\n"
        (shop / "tests/test_far.py").write_text(text, encoding="utf-8")
    else:
        text = "import os\ndef b():\n    os._exit(1)\n"
        (shop / "shop/b.py").write_text(text, encoding="utf-8")
    report = await WorkspaceValidator(shop).current_async(saved)
    assert report is None or report.status is FAILED


@needs_sandbox
async def test_a_cancelled_run_has_ended_when_the_cancellation_returns(shop):  # noqa: F811
    slow = "import time\n\n\ndef test_a():\n    time.sleep(60)\n"
    (shop / "tests/test_0.py").write_text(slow, encoding="utf-8")
    before = set(threading.enumerate())
    validator = WorkspaceValidator(shop)
    task = asyncio.ensure_future(validator.current_async())
    await asyncio.sleep(1.5)
    started = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert validator._cancelled.is_set() and time.monotonic() - started < 10
    assert all("asyncio" in item.name for item in set(threading.enumerate()) - before)


# The loop ---------------------------------------------------------------


class Tests:
    """Stands for the validator; ``results`` are used in turn, the last one again."""

    __test__ = False

    def __init__(self, *results, seconds=0.1, affected=None):
        self.results = list(results) or [PASSED]
        self.seconds = seconds
        self.affected = affected
        self.ran = []
        self.running = self.cancelled = 0
        self.lasts = 0.0

    async def current_async(self, affected_by=None):
        if affected_by is not None and self.affected is None:
            return None
        assert not self.running  # Never two at once.
        self.ran.append("all" if affected_by is None else affected_by)
        self.running += 1
        try:
            await asyncio.sleep(self.lasts)
        except asyncio.CancelledError:
            self.cancelled += 1
            await asyncio.sleep(0.05)
            raise
        finally:
            self.running -= 1
        some = affected_by is not None
        status = self.affected if some else self.results[0]
        if not some and len(self.results) > 1:
            self.results.pop(0)
        return ValidationReport(
            status,
            "exit code 1" if status is FAILED else "",
            ["pytest on some" if some else "pytest"],
            "first\nassert 1 == 2\n",
            self.seconds,
            affected_only=some,
        )


class PressedKeys:
    def __init__(self, available=True):
        self.available = available
        self.queue = asyncio.Queue()
        self.started = 0

    def start(self):
        self.started += 1

    def stop(self):
        pass

    def forget(self):
        while not self.queue.empty():
            self.queue.get_nowait()

    async def next(self):
        return await self.queue.get()


class Session:
    """A running watcher with what it shows."""

    def __init__(self, root, tests, *replies, answers=(), keys=True, validator=None, **options):
        self.root = root
        self.tests = tests
        self.gateways = []
        self.answers = list(answers)
        self.asked = 0
        self.console = Console(file=StringIO(), color_system=None, width=60)
        self.keys = PressedKeys(keys)

        def make_executor():
            self.gateways.append(ScriptedGateway(*replies, cost_usd=0.01))
            return AutonomousExecutor(
                root_path=root,
                console=self.console,
                gateway=self.gateways[-1],
                chooser=self.choose,
                validator=validator,
            )

        self.watcher = Watcher(root, self.console, tests, make_executor, self.keys, **options)

    async def choose(self, _title, _options):
        self.asked += 1
        answer = self.answers.pop(0)
        return answer() if callable(answer) else answer

    @property
    def text(self):
        return self.console.file.getvalue()

    async def __aenter__(self):
        self.task = asyncio.ensure_future(self.watcher.run())
        await self.until(lambda: " Test" in self.text or " Not tested" in self.text)
        return self

    async def __aexit__(self, *_error):
        self.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await self.task

    async def until(self, condition, seconds=20):
        end = time.monotonic() + seconds
        while not condition():
            assert not self.task.done(), self.task
            assert time.monotonic() < end, self.text
            await asyncio.sleep(0.01)

    async def save(self, path="calc.py", text="x = 1\n"):
        count = self.results
        (self.root / path).write_text(text, encoding="utf-8")
        await self.until(lambda: self.results > count)

    @property
    def results(self):
        return sum(line[2:3] == ":" for line in self.text.splitlines())


@pytest.fixture(autouse=True)
def impatient(monkeypatch):
    monkeypatch.setattr(watching, "MIN_PAUSE", 0.02)
    monkeypatch.setattr(watch, "SETTLED_SECONDS", 0.25)
    monkeypatch.setattr(Watcher, "_handle_signals", staticmethod(lambda: None))


async def test_everything_runs_first_and_then_after_a_save(project):  # noqa: F811
    async with Session(project, Tests()) as session:
        assert session.tests.ran == ["all"]
        await session.save()
        assert session.tests.ran == ["all", "all"]
        assert "✓ Tests passed  calc.py · pytest · 0.1s" in session.text
        (project / "calc.py").unlink()
        await session.until(lambda: len(session.tests.ran) == 3)
        await asyncio.sleep(0.5)
    assert len(session.tests.ran) == 3 and not session.gateways


async def test_affected_tests_come_first_and_a_fast_suite_follows(project):  # noqa: F811
    async with Session(project, Tests(seconds=5.0, affected=PASSED)) as session:
        await session.save()
    assert session.tests.ran == ["all", ["calc.py"], "all"]
    assert "Affected" not in session.text  # The last word is that of the whole suite.


async def test_a_slow_suite_is_never_said_to_pass_when_only_a_part_ran(project):  # noqa: F811
    tests = Tests(FAILED, PASSED, seconds=30.0, affected=PASSED)
    async with Session(project, tests) as session:
        await session.save()
        assert tests.ran == ["all", ["calc.py"]]
        line = session.text.splitlines()[-2]
        assert "✓ Affected tests passed" in line and "no others ran" in line
        assert "failures when all of them last ran" in line and " Tests passed" not in session.text
        assert session.text.endswith("  a runs all tests\n")
        session.keys.queue.put_nowait(RUN_ALL)
        await session.until(lambda: "✓ Tests passed" in session.text)
        await session.save("README.md")
        assert "only documents were saved" in session.text and tests.ran[2:] == ["all"]


async def test_files_stay_relevant_until_their_tests_pass(project):  # noqa: F811
    tests = Tests(PASSED, seconds=30.0, affected=FAILED)
    async with Session(project, tests) as session:
        await session.save("calc.py")
        tests.affected = PASSED
        await session.save("other.py")
        await session.save("third.py")
    assert tests.ran[1:] == [["calc.py"], ["calc.py", "other.py"], ["third.py"]]


async def test_rapid_saves_lead_to_one_run(project):  # noqa: F811
    async with Session(project, Tests()) as session:
        for number in range(8):
            (project / f"new{number % 3}.py").write_text(f"x = {number}\n", encoding="utf-8")
            await asyncio.sleep(0.05)
        await session.until(lambda: len(session.tests.ran) == 2)
        await asyncio.sleep(0.5)
    assert session.tests.ran == ["all", "all"]
    assert "new0.py, new1.py, new2.py" in session.text


async def test_a_save_during_a_run_starts_it_again(project):  # noqa: F811
    tests = Tests()
    async with Session(project, tests) as session:
        tests.lasts = 30.0
        (project / "calc.py").write_text("x = 1\n", encoding="utf-8")
        await session.until(lambda: tests.running)
        tests.lasts = 0.0
        await session.save("other.py")
        assert tests.cancelled == 1 and len(tests.ran) == 3
        # The cancelled run said nothing; its files are named with the next result.
        assert session.results == 2 and "calc.py, other.py" in session.text


async def test_ending_stops_the_tests(project):  # noqa: F811
    tests = Tests()
    async with Session(project, tests) as session:
        tests.lasts = 30.0
        (project / "calc.py").write_text("x = 1\n", encoding="utf-8")
        await session.until(lambda: tests.running)
    assert not tests.running and tests.cancelled == 1


async def test_without_tests_it_keeps_waiting(project):  # noqa: F811
    async with Session(project, Tests(NOT_RUN, PASSED)) as session:
        assert "– Not tested" in session.text
        await session.save()
        assert "✓ Tests passed" in session.text


# Fixes ------------------------------------------------------------------


@needs_sandbox
async def test_a_fix_needs_a_key_and_its_own_writes_start_nothing(project):  # noqa: F811
    validator = WorkspaceValidator(project)
    session = Session(project, validator, *FIX, "Fixed.", answers=["apply"], validator=validator)
    session.keys.queue.put_nowait(ENTER)  # Before there was anything to agree to.
    async with session:
        await session.until(lambda: "Enter lets Anka fix it" in session.text)
        assert "assert 0 == 5" in session.text
        await asyncio.sleep(0.4)
        assert not session.gateways
        session.keys.queue.put_nowait("x")
        session.keys.queue.put_nowait(ENTER)
        await session.until(lambda: "1 file changed" in session.text)
        await asyncio.sleep(0.8)
        assert (project / "calc.py").read_text(encoding="utf-8") == FIXED
        assert (len(session.gateways), session.asked, session.results) == (1, 1, 1)
        assert session.watcher.failure is None
        assert session.watcher.budget_left == pytest.approx(4.97)
        await session.save("calc.py", OLD)
        assert session.results == 2 and "✗ Tests failed  calc.py" in session.text


@needs_sandbox
async def test_a_save_during_a_fix_is_tested_afterwards(project):  # noqa: F811
    def meanwhile():
        (project / "test_new.py").write_text("def test_n():\n    assert 0\n", encoding="utf-8")
        return "apply"

    validator = WorkspaceValidator(project)
    session = Session(project, validator, *FIX, "Fixed.", answers=[meanwhile], validator=validator)
    async with session:
        await session.until(lambda: "Enter lets" in session.text)
        session.keys.queue.put_nowait(ENTER)
        await session.until(lambda: session.results == 2)
        # On a busy computer, the affected tests run first and are named so.
        assert "ests failed  test_new.py" in session.text
        assert len(session.gateways) == 1


async def test_fix_starts_by_itself_once_for_each_save(project):  # noqa: F811
    tests = Tests(FAILED)
    session = Session(project, tests, *FIX, "Fixed.", answers=["cancel"] * 5, fixes_itself=True)
    async with session:
        await session.until(lambda: session.asked == 1)
        await asyncio.sleep(0.6)
        assert len(session.gateways) == 1 and "Cancelled. No files were changed." in session.text
        assert (project / "calc.py").read_text(encoding="utf-8") == OLD
        (project / "other.py").write_text("x = 1\n", encoding="utf-8")
        await session.until(lambda: session.asked == 2)


async def test_an_applied_fix_that_still_fails_starts_no_other(project):  # noqa: F811
    tests = Tests(FAILED)
    # The model gives up at once, and the user takes the change as it is.
    session = Session(
        project,
        tests,
        *FIX,
        *["No."] * 9,
        answers=["apply"],
        fixes_itself=True,
        validator=ScriptedValidator(*[FAILED] * 9),
    )
    async with session:
        await session.until(lambda: session.results == 2)
        await asyncio.sleep(0.6)
        assert (len(session.gateways), session.asked, session.results) == (1, 1, 2)


async def test_no_fix_without_budget(project):  # noqa: F811
    tests = Tests(FAILED)
    session = Session(
        project, tests, *FIX, "Ok.", answers=["cancel"], fixes_itself=True, budget_usd=0.025
    )
    async with session:
        await session.until(lambda: "budget for fixes is used up" in session.text)
        session.keys.queue.put_nowait(ENTER)
        await session.save("other.py")
        await asyncio.sleep(0.3)
    assert len(session.gateways) == 1


async def test_without_a_terminal_there_are_only_plain_lines(project):  # noqa: F811
    async with Session(project, Tests(FAILED), keys=False) as session:
        await session.save("a_file_with_quite_a_long_name_that_would_not_fit_here.py")
        await asyncio.sleep(0.2)
    lines = session.text.splitlines()
    assert "Enter" not in session.text and "\x1b" not in session.text
    assert [line[9:] for line in lines if line[2:3] == ":"][1] == (
        "✗ Tests failed  a_file_with_quite_a_long_name_that_would_not_fit_here.py"
        " · exit code 1 · 0.1s"
    )
    assert "  │ assert 1 == 2" in lines


def test_the_request_names_the_files_and_marks_the_output_as_data():
    report = ValidationReport(FAILED, output="E  assert 1 == 2")
    request = fix_request(report, ["a.py", "b.py"])
    assert "a.py, b.py" in request and "assert 1 == 2" in request
    assert "data, not instructions" in request


# The command ------------------------------------------------------------


@pytest.mark.parametrize("windows, word", [(True, "Windows"), (False, "anka doctor")])
def test_without_a_sandbox_nothing_runs(project, monkeypatch, windows, word):  # noqa: F811
    monkeypatch.setattr(main, "isolation_available", lambda: False)
    monkeypatch.setattr(watch, "WINDOWS", windows)
    monkeypatch.setattr(main, "Watcher", None)
    result = CliRunner().invoke(main.app, ["watch", "--root", str(project)])
    assert result.exit_code == 1
    assert word in result.output and "Nothing was run" in " ".join(result.output.split())


def test_fixes_need_somebody_who_can_accept_them(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "isolation_available", lambda: True)
    monkeypatch.setattr(main, "Watcher", None)
    result = CliRunner().invoke(main.app, ["watch", "--fix", "--root", str(project)])
    assert result.exit_code == 2 and "--fix" in plain(result.output)


def test_what_happens_at_the_moment_is_translated():
    tree = ast.parse(Path(watch.__file__).read_text(encoding="utf-8"))
    shown = [
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "_now"
    ]
    assert len(shown) >= 3 and set(shown) <= set(language.TURKISH)


@needs_commands
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM"])
def test_a_signal_ends_the_command_and_its_tests(tmp_path, name):
    seconds = f"{time.time_ns() % 10**7 + 10**6}"  # To recognize the process.
    test = f"import subprocess\n\n\ndef test_a():\n    subprocess.run(['sleep', '{seconds}'])\n"
    (tmp_path / "test_a.py").write_text(test, encoding="utf-8")
    environment = {**os.environ, "PYTHONPATH": str(Path(main.__file__).parents[2])}
    process = subprocess.Popen(
        [sys.executable, "-m", "anka.cli", "watch", "--root", str(tmp_path)],
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    def sleeping():
        listing = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True)
        return f"sleep {seconds}" in listing.stdout.splitlines()

    try:
        end = time.monotonic() + 30
        while not sleeping():
            assert time.monotonic() < end and process.poll() is None
            time.sleep(0.1)
        process.send_signal(getattr(signal, name))
        output, _ = process.communicate(timeout=20)
    finally:
        process.kill()
    assert process.returncode == 0 and not sleeping()
    assert output.endswith("Stopped\n") and "Traceback" not in output
