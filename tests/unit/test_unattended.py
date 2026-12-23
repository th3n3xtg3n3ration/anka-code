"""Validation, repair, and safety behavior of tasks that nobody is watching."""

import subprocess
import sys
from io import StringIO

import pytest
from rich.console import Console

from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import isolation_available
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.gateway import GatewayResponse

SPEC = '{"project_name": ".", "project_type": "Library", "change_mode": "modify"}'
PLAN = '[{"path": "calc.py", "description": "Calculator"}]'
BROKEN = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"

needs_sandbox = pytest.mark.skipif(
    not isolation_available(), reason="no sandbox mechanism on this system"
)


class ScriptedGateway:
    def __init__(self, *responses, before_reply=None, **response_fields):
        self.responses = list(responses)
        self.prompts = []
        self.models = []
        self.before_reply = before_reply
        self.response_fields = {"prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.01}
        self.response_fields.update(response_fields)

    def default_model(self):
        return "configured-model"

    async def execute_request(self, request):
        self.prompts.append(request.prompt)
        self.models.append(request.model_name)
        if self.before_reply:
            self.before_reply(len(self.prompts))
        return GatewayResponse(
            text=self.responses.pop(0), model_name=request.model_name, **self.response_fields
        )


class ScriptedValidator:
    def __init__(self, *statuses):
        self.statuses = list(statuses)

    async def validate_async(self, _patches):
        status = self.statuses.pop(0)
        return ValidationReport(status, "scripted", ["pytest"], "calc.py: assertion failed")


def make_executor(root, gateway, **kwargs):
    console = Console(file=StringIO(), color_system=None, force_terminal=False)
    return AutonomousExecutor(root_path=root, console=console, gateway=gateway, **kwargs)


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
    (root / "test_calc.py").write_text(TEST, encoding="utf-8")
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    return root


@needs_sandbox
async def test_failing_change_is_repaired_and_applied(project):
    gateway = ScriptedGateway(SPEC, PLAN, BROKEN, FIXED)
    executor = make_executor(project, gateway, require_tests=True)

    assert await executor.execute_autonomous_task("Implement add", "Autonomous")

    outcome = executor.last_outcome
    assert outcome.validation.status is ValidationStatus.PASSED
    assert outcome.repairs == 1
    assert "assert -1 == 5" in gateway.prompts[-1]
    assert (project / "calc.py").read_text() == FIXED
    assert outcome.usage.requests == 4
    assert outcome.usage.total_tokens == 60
    assert outcome.usage.cost_usd == pytest.approx(0.04)
    assert set(gateway.models) == {"configured-model"}


@needs_sandbox
async def test_change_that_never_passes_is_not_applied(project):
    original = (project / "calc.py").read_text()
    also_broken = "def add(a, b):\n    return a * b\n"
    executor = make_executor(project, ScriptedGateway(SPEC, PLAN, BROKEN, also_broken, BROKEN))

    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")

    assert "Tests failed" in executor.last_outcome.error
    assert "also fail without this change" in executor.last_outcome.error
    assert (project / "calc.py").read_text() == original


@needs_sandbox
def test_ignored_files_are_not_exposed_to_tests(project):
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    (project / ".gitignore").write_text(".env\n", encoding="utf-8")
    (project / ".env").write_text("SECRET=1", encoding="utf-8")
    (project / "test_calc.py").write_text(
        "from pathlib import Path\n\n\ndef test_env():\n    assert not Path('.env').exists()\n",
        encoding="utf-8",
    )
    assert WorkspaceValidator(project).validate([]).status is ValidationStatus.PASSED


async def test_untested_change_needs_explicit_permission(tmp_path):
    gateway = ScriptedGateway(SPEC, PLAN, FIXED)
    strict = make_executor(
        tmp_path,
        gateway,
        validator=ScriptedValidator(ValidationStatus.NOT_RUN),
        require_tests=True,
    )
    assert not await strict.execute_autonomous_task("Implement add", "Autonomous")
    assert not (tmp_path / "calc.py").exists()


async def test_existing_tests_are_never_rewritten_by_repair(tmp_path):
    (tmp_path / "test_calc.py").write_text(TEST, encoding="utf-8")
    plan = '[{"path": "calc.py"}, {"path": "test_calc.py"}]'
    gateway = ScriptedGateway(SPEC, plan, BROKEN, TEST, FIXED)
    executor = make_executor(
        tmp_path,
        gateway,
        validator=ScriptedValidator(
            ValidationStatus.FAILED, ValidationStatus.PASSED, ValidationStatus.PASSED
        ),
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert not gateway.responses
    assert (tmp_path / "test_calc.py").read_text() == TEST


async def test_concurrent_edit_is_not_overwritten(tmp_path):
    target = tmp_path / "calc.py"
    target.write_text("original", encoding="utf-8")

    def edit_during_generation(request_number):
        if request_number == 3:
            target.write_text("edited by a person", encoding="utf-8")

    executor = make_executor(
        tmp_path,
        ScriptedGateway(SPEC, PLAN, FIXED, before_reply=edit_during_generation),
        validator=ScriptedValidator(ValidationStatus.PASSED),
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "changed while the task was running" in executor.last_outcome.error
    assert target.read_text() == "edited by a person"


async def test_whole_file_is_shown_before_it_is_rewritten(tmp_path):
    long_file = "x = 1\n" * 3_000 + "LAST_LINE = True\n"
    (tmp_path / "calc.py").write_text(long_file, encoding="utf-8")
    gateway = ScriptedGateway(SPEC, PLAN, FIXED)
    executor = make_executor(
        tmp_path, gateway, validator=ScriptedValidator(ValidationStatus.PASSED)
    )
    await executor.execute_autonomous_task("Implement add", "PlanOnly")
    assert long_file in gateway.prompts[-1]


async def test_truncated_model_output_is_rejected(tmp_path):
    executor = make_executor(
        tmp_path, ScriptedGateway(SPEC, PLAN, FIXED, finish_reason="max_tokens")
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "cut off" in executor.last_outcome.error


async def test_undo_restores_and_protects_later_edits(tmp_path):
    target = tmp_path / "calc.py"
    target.write_text("original", encoding="utf-8")
    plan = '[{"path": "calc.py"}, {"path": "pkg/new.py"}]'

    async def apply():
        executor = make_executor(
            tmp_path,
            ScriptedGateway(SPEC, plan, FIXED, "VALUE = 1"),
            validator=ScriptedValidator(ValidationStatus.PASSED),
        )
        assert await executor.execute_autonomous_task("Implement add", "Autonomous")

    await apply()
    CheckpointStore(tmp_path).undo()
    assert target.read_text() == "original"
    assert not (tmp_path / "pkg/new.py").exists()

    await apply()
    target.write_text("newer edit", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed after the task"):
        CheckpointStore(tmp_path).undo()
    assert target.read_text() == "newer edit"
    assert (tmp_path / "pkg/new.py").exists()


@pytest.mark.parametrize("path", [".GIT/hooks/pre-commit", "sub/.git/config", ".anka.yaml"])
async def test_control_files_are_protected(tmp_path, path):
    executor = make_executor(tmp_path, ScriptedGateway(SPEC, f'[{{"path": "{path}"}}]', "x = 1"))
    assert not await executor.execute_autonomous_task("Do it", "Autonomous")
    assert "Protected" in executor.last_outcome.error
    assert not (tmp_path / path).exists()


async def test_change_that_needs_weaker_tests_is_not_applied_unattended(tmp_path):
    (tmp_path / "test_calc.py").write_text(TEST, encoding="utf-8")
    plan = '[{"path": "calc.py"}, {"path": "test_calc.py"}]'
    executor = make_executor(
        tmp_path,
        ScriptedGateway(SPEC, plan, BROKEN, "def test_nothing():\n    pass\n"),
        validator=ScriptedValidator(ValidationStatus.PASSED, ValidationStatus.FAILED),
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "existing tests were changed" in executor.last_outcome.error
    assert (tmp_path / "test_calc.py").read_text() == TEST


async def test_invented_directory_is_mapped_to_the_existing_file(tmp_path):
    (tmp_path / "calc.py").write_text("old = 1\n", encoding="utf-8")
    plan = '[{"path": "calc/calc.py"}, {"path": "calc.py"}]'
    executor = make_executor(
        tmp_path,
        ScriptedGateway(SPEC, plan, FIXED),
        validator=ScriptedValidator(ValidationStatus.PASSED),
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.files == ["calc.py"]
    assert not (tmp_path / "calc").exists()


async def test_unrelated_failure_is_not_blamed_on_a_new_file(tmp_path):
    class BrokenProject:
        async def validate_async(self, _patches):
            return ValidationReport(ValidationStatus.FAILED, "exit 1", ["pytest"], "test_old: no")

    gateway = ScriptedGateway(SPEC, '[{"path": "hello.py"}]', FIXED)
    executor = make_executor(tmp_path, gateway, validator=BrokenProject(), require_tests=True)
    assert not await executor.execute_autonomous_task("Write a script", "Autonomous")
    assert "already fail without this change" in executor.last_outcome.error
    assert len(gateway.prompts) == 3  # No repair was attempted.


async def test_repeated_wrong_answer_stops_the_repair_loop(tmp_path):
    executor = make_executor(
        tmp_path,
        ScriptedGateway(SPEC, PLAN, BROKEN, BROKEN),
        validator=ScriptedValidator(ValidationStatus.FAILED, ValidationStatus.NOT_RUN),
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "repeated the rejected code" in executor.last_outcome.error
