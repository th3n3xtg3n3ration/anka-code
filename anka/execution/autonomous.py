"""Let the agent work on a copy, test the result, and apply it as a whole."""

from __future__ import annotations

import asyncio
import tempfile
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Set, TypeVar

from rich.console import Console
from rich.text import Text

from anka.agent import Agent
from anka.agent.checks import LAX_TESTS, tests_and_code, tests_need_the_change
from anka.agent.engine import repair_request
from anka.agent.hooks import Hooks
from anka.agent.permissions import Permissions
from anka.agent.tools import UNATTENDED
from anka.cli.config import ConfigManager
from anka.cli.credentials import CredentialManager
from anka.cli.language import counted, t
from anka.cli.ui.approval import ApprovalManager, Chooser
from anka.cli.ui.palette import LOOK
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.run import RunGuidanceRenderer
from anka.cli.ui.style import printable
from anka.cli.ui.task_view import TaskView
from anka.conversation.session import SessionManager
from anka.execution.changes import FileChange, as_patch, decides_tests, is_test_file
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.execution.workspace_copy import WorkspaceCopy
from anka.gateway import AIGateway, MeteredGateway, TaskUsage
from anka.workspace import resolve_workspace_path

UNATTENDED_MODES = {"autonomous", "unrestricted"}
PLAN_MODES = {"plan", "planonly", "plan-only"}
MAX_DIFF_CHARS = 200_000
T = TypeVar("T")


@dataclass
class TaskOutcome:
    """Structured result of one task, for callers that cannot read the console."""

    status: str  # "applied", "planned", "answered", "cancelled", or "failed"
    error: Optional[str] = None
    # What the model said at the end.
    text: str = ""
    files: List[str] = field(default_factory=list)
    # The change as a patch, applied or not; empty when it is too long to keep.
    diff: str = ""
    validation: Optional[ValidationReport] = None
    repairs: int = 0
    tests_replaced: bool = False
    # Whether changed tests fail without the change; None when that was not checked.
    tests_prove_change: Optional[bool] = None
    checkpoint_id: Optional[str] = None
    usage: TaskUsage = field(default_factory=TaskUsage)

    @property
    def succeeded(self) -> bool:
        return self.status in {"applied", "planned", "answered"}

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable summary."""
        validation = self.validation
        return {
            "status": self.status,
            "error": self.error,
            "text": self.text,
            "files": self.files,
            "diff": self.diff,
            "validation": validation.status.value if validation else None,
            "validation_reason": validation.reason if validation else None,
            "validation_commands": validation.commands if validation else [],
            "repairs": self.repairs,
            "tests_replaced": self.tests_replaced,
            "tests_prove_change": self.tests_prove_change,
            "checkpoint_id": self.checkpoint_id,
            "requests": self.usage.requests,
            "tokens": self.usage.total_tokens,
            "cost_usd": round(self.usage.cost_usd, 6),
            "models": dict(self.usage.models),
        }


async def _in_thread(work: Callable[[], T]) -> T:
    """Run in a thread, and outlive a cancellation until the thread is done with the files."""
    task = asyncio.ensure_future(asyncio.to_thread(work))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()
        raise


class AutonomousExecutor:
    """Run one task from the request to the files, without a conversation."""

    def __init__(
        self,
        root_path: Optional[Path] = None,
        console: Optional[Console] = None,
        gateway: Optional[AIGateway] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
        model_name: Optional[str] = None,
        validator: Optional[WorkspaceValidator] = None,
        require_tests: bool = False,
        chooser: Optional[Chooser] = None,
        live: bool = True,
    ) -> None:
        self.root_path = (root_path or Path.cwd()).resolve()
        self.console = console or Console()
        self.view = TaskView(self.console)
        # Off when the caller draws ``view`` itself.
        self.live = live
        self.plan = PlanRenderer(self.console)
        self.approval = ApprovalManager(self.console, input_reader=input_reader, chooser=chooser)
        self.guidance = RunGuidanceRenderer(self.console)
        self.gateway = MeteredGateway(gateway or AIGateway(credential_manager=CredentialManager()))
        self.model_name = model_name
        config = ConfigManager(workspace_path=self.root_path).load_config()
        settings = config.validation
        self.formatters = config.format
        self.second_look = settings.second_look
        self.linters = config.lint
        self.hooks = Hooks(**config.hooks.model_dump())
        self.max_repairs = settings.max_repairs
        self.validator = validator or WorkspaceValidator(
            self.root_path, settings.commands, settings.timeout_seconds
        )
        self.require_tests = require_tests
        # Pictures that belong to the current task.
        self.images: List[Dict[str, str]] = []
        self.checkpoints = CheckpointStore(self.root_path)
        self.last_outcome: Optional[TaskOutcome] = None

    async def execute_autonomous_task(
        self,
        user_prompt: str,
        approval_mode: str = "Safe",
        max_budget_usd: Optional[float] = None,
        images: Sequence[Dict[str, str]] = (),
    ) -> bool:
        """Run one task; details are left in ``last_outcome``."""
        outcome = TaskOutcome(status="failed")
        self.last_outcome = outcome
        self.images = list(images)
        self.view.begin()
        try:
            self.gateway.start_task(max_budget_usd)
            outcome.usage = self.gateway.usage
            await self._execute(outcome, user_prompt, approval_mode.lower())
        except Exception as exc:
            outcome.status = "failed"
            outcome.error = str(exc) or type(exc).__name__
        finally:
            self.view.end()
        if outcome.status == "failed":
            self.view.failed(outcome.error or "Unknown error")
        said = outcome.error or outcome.text
        for problem in await self.hooks.finished(
            self.root_path, outcome.status, outcome.files, said
        ):
            self.view.notice(f"A hook failed: {problem}")
        return outcome.succeeded

    async def _execute(self, outcome: TaskOutcome, user_prompt: str, approval_mode: str) -> None:
        unattended = approval_mode in UNATTENDED_MODES
        if self.live:
            self.view.start_live()
        changes = await self._work_on_a_copy(outcome, user_prompt, unattended)
        self.view.end()
        outcome.files = [change.path for change in changes]
        diff = as_patch(changes)
        outcome.diff = diff if len(diff) <= MAX_DIFF_CHARS else ""
        if not changes:
            if unattended:
                said = f": {outcome.text.splitlines()[0]}" if outcome.text else ""
                raise RuntimeError(f"The model changed nothing{said}")
            outcome.status = "answered"
            return
        report = outcome.validation
        assert report is not None

        self.console.print()
        if not unattended and approval_mode not in PLAN_MODES:
            self.plan.render_plan(changes)
        if approval_mode in PLAN_MODES:
            self.plan.render_plan(changes, preview=True)
            self.console.print(Text(t("Plan only: no files were changed."), style=LOOK.muted))
            outcome.status = "planned"
            return

        if unattended and report.status is ValidationStatus.FAILED:
            raise RuntimeError(f"Tests failed, so nothing was applied: {report.reason}")
        if outcome.tests_replaced:
            message = "Tests pass only because existing tests or their settings were changed"
            if unattended:
                raise RuntimeError(f"{message}; review this change with `anka run`")
            self.console.print(Text(f"! {t(message)}\n", style=LOOK.warn))
        if unattended and self.require_tests and report.status is not ValidationStatus.PASSED:
            raise RuntimeError(f"The change could not be tested: {report.reason}")

        if not await self.approval.prompt_approval(changes, approval_mode=approval_mode):
            self.console.print(Text(t("Cancelled. No files were changed."), style=LOOK.muted))
            outcome.status = "cancelled"
            return

        outcome.checkpoint_id = self._apply(user_prompt, changes)
        outcome.status = "applied"
        count = counted(len(changes), "{count} file changed", "{count} files changed")
        names = printable(", ".join(outcome.files[:10])) + (" …" if len(changes) > 10 else "")
        self.console.print(
            Text.assemble(("✓ ", LOOK.good), count, (f"  {names}", LOOK.muted)), highlight=False
        )
        self.guidance.render_guidance(changes)
        if not unattended:
            self._open_generated_page(changes)

    async def _work_on_a_copy(
        self, outcome: TaskOutcome, user_prompt: str, unattended: bool
    ) -> List[FileChange]:
        """Let the agent work until the tests pass or its attempts are used up."""
        model = self.model_name or await asyncio.to_thread(self.gateway.gateway.default_model)
        with tempfile.TemporaryDirectory(prefix="anka-task-") as directory:
            scratch = Path(directory).resolve()
            self.view.working("Copying the project")
            copy = await _in_thread(lambda: WorkspaceCopy(self.root_path, scratch / "work"))
            # Nothing the agent keeps for itself outlives the copy.
            agent = Agent(
                self.gateway,
                copy.root,
                self.view,
                session_manager=SessionManager(scratch / "sessions"),
                permissions=Permissions(copy.root, scratch / "permissions.json"),
                checkpoints=CheckpointStore(copy.root, scratch / "checkpoints"),
                formatters=self.formatters,
                second_look=self.second_look,
                linters=self.linters,
                hooks=self.hooks,
            )
            try:
                return await self._work_and_test(
                    outcome, agent, copy, user_prompt, model, unattended
                )
            finally:
                agent.toolbox.close()

    async def _work_and_test(
        self,
        outcome: TaskOutcome,
        agent: Agent,
        copy: WorkspaceCopy,
        request: str,
        model: str,
        unattended: bool,
    ) -> List[FileChange]:
        written: Set[str] = set()
        baseline: Optional[ValidationReport] = None
        told_lax = False
        while True:
            turn = await agent.run(request, model=model, mode=UNATTENDED, images=self.images)
            self.images = []  # They are part of the conversation now.
            agent.second_look = False  # Only the first request is the user's.
            outcome.text = turn.text
            if turn.status == "stopped" and unattended:
                raise RuntimeError("The model stopped before the task was done")
            written.update(turn.changed)
            changes = await _in_thread(lambda: copy.changes(written))
            if not changes:
                return []
            self.view.working("Testing the change")
            report = await self.validator.validate_async(changes)
            outcome.validation = report
            if report.status is ValidationStatus.PASSED and tests_and_code(changes):
                self.view.working("Trying the tests without the change")
                tests = [change for change in changes if decides_tests(change.path)]
                proven = await tests_need_the_change(self.validator, tests)
                outcome.tests_prove_change = proven
                if proven is False and not told_lax and turn.status != "stopped":
                    told_lax, request = True, LAX_TESTS
                    continue
            if report.status is not ValidationStatus.FAILED:
                break
            if baseline is None:
                self.view.working("Checking whether the tests passed before")
                baseline = await self.validator.validate_async([])
            failed_before = baseline.status is ValidationStatus.FAILED
            if failed_before and self._cannot_be_the_cause(changes, report):
                report = outcome.validation = ValidationReport(
                    ValidationStatus.NOT_RUN,
                    "the project's tests already failed before this change",
                    report.commands,
                )
                break
            if outcome.repairs >= self.max_repairs or turn.status == "stopped":
                if failed_before:
                    report.reason += " (the tests also fail without this change)"
                break
            self.view.tests(report, outcome.repairs)
            outcome.repairs += 1
            request = repair_request(report.failure_excerpt)

        self.view.tests(report, outcome.repairs)
        if report.status is ValidationStatus.PASSED:
            if outcome.tests_prove_change is not None:
                self.view.proof(outcome.tests_prove_change)
            outcome.tests_replaced = await self._needs_other_tests(changes)
        return changes

    async def _needs_other_tests(self, changes: List[FileChange]) -> bool:
        """Return True when the project's own tests, as they were, reject the change."""
        guarded = [change for change in changes if decides_tests(change.path)]
        if all(
            change.before is None
            and is_test_file(change.path)
            and Path(change.path).name != "conftest.py"
            for change in guarded
        ):
            return False  # New tests cannot weaken the existing ones.
        self.view.working("Checking the original tests")
        rest = [change for change in changes if change not in guarded]
        original = await self.validator.validate_async(rest)
        return original.status is ValidationStatus.FAILED

    @staticmethod
    def _cannot_be_the_cause(changes: List[FileChange], report: ValidationReport) -> bool:
        """New files that the failure does not mention are unlikely to have caused it."""
        return all(
            change.before is None and Path(change.path).stem not in report.output
            for change in changes
        )

    def _apply(self, description: str, changes: List[FileChange]) -> str:
        """Write all changes or none; return the restore point."""
        targets = [resolve_workspace_path(self.root_path, change.path) for change in changes]
        for change, target in zip(changes, targets):
            if target.exists() and not target.is_file():
                raise RuntimeError(f"{change.path} is not a regular file")
            current = target.read_bytes() if target.is_file() else None
            if current != change.before:
                raise RuntimeError(f"{change.path} changed while the task was running")
        checkpoint = self.checkpoints.begin(" ".join(description.split())[:200])
        try:
            for change in changes:
                checkpoint.write(change.path, change.after, change.mode)
        except BaseException:
            checkpoint.roll_back()
            raise
        checkpoint.finish()
        return checkpoint.id

    def _open_generated_page(self, changes: List[FileChange]) -> None:
        for change in changes:
            if Path(change.path).name == "index.html" and change.after is not None:
                webbrowser.open((self.root_path / change.path).as_uri())
                return
