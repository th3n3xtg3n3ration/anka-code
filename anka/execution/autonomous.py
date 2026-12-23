"""Plan, validate, repair, approve, and apply one repository task."""

from __future__ import annotations

import os
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from rich.console import Console
from rich.markup import escape

from anka.cli.config import ConfigManager
from anka.cli.credentials import CredentialManager
from anka.cli.ui import UXRenderer
from anka.cli.ui.approval import Chooser
from anka.cli.ui.palette import LOOK
from anka.context.builder import WorkspaceContextBuilder
from anka.execution.checkpoint import CheckpointStore, sha256
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.gateway import AIGateway, BudgetExceededError, TaskUsage
from anka.generation.pipeline import GeneratedPatch, V2ProjectPipeline, is_test_file
from anka.workspace import atomic_write, resolve_workspace_path

# Kept as the public name for callers that build patches themselves.
ProposedPatch = GeneratedPatch


@dataclass
class TaskOutcome:
    """Structured result of one task, for callers that cannot read the console."""

    status: str  # "applied", "planned", "cancelled", or "failed"
    error: Optional[str] = None
    files: List[str] = field(default_factory=list)
    validation: Optional[ValidationReport] = None
    repairs: int = 0
    tests_replaced: bool = False
    checkpoint_id: Optional[str] = None
    usage: TaskUsage = field(default_factory=TaskUsage)

    @property
    def succeeded(self) -> bool:
        return self.status in {"applied", "planned"}

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serializable summary."""
        validation = self.validation
        return {
            "status": self.status,
            "error": self.error,
            "files": self.files,
            "validation": validation.status.value if validation else None,
            "validation_reason": validation.reason if validation else None,
            "validation_commands": validation.commands if validation else [],
            "repairs": self.repairs,
            "tests_replaced": self.tests_replaced,
            "checkpoint_id": self.checkpoint_id,
            "requests": self.usage.requests,
            "tokens": self.usage.total_tokens,
            "cost_usd": round(self.usage.cost_usd, 6),
            "models": dict(self.usage.models),
        }


class AutonomousExecutor:
    """Orchestrates workspace indexing, generation, validation, and disk writes."""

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
    ) -> None:
        self.root_path = (root_path or Path.cwd()).resolve()
        self.console = console or Console()
        self.ux = UXRenderer(self.console, input_reader=input_reader, chooser=chooser)
        self.gateway = gateway or AIGateway(credential_manager=CredentialManager())
        self.context_builder = WorkspaceContextBuilder(self.root_path)
        self.pipeline = V2ProjectPipeline(self.gateway, self.root_path, model_name)
        self.pipeline.gateway.on_stream = self.ux.activity.stream
        settings = ConfigManager(workspace_path=self.root_path).load_config().validation
        self.max_repairs = settings.max_repairs
        self.validator = validator or WorkspaceValidator(
            self.root_path, settings.commands, settings.timeout_seconds
        )
        self.require_tests = require_tests
        self.checkpoints = CheckpointStore(self.root_path)
        self.last_outcome: Optional[TaskOutcome] = None

    def set_model(self, model_name: Optional[str]) -> None:
        """Select the model for subsequent tasks."""
        self.pipeline.gateway.model_name = model_name

    async def execute_autonomous_task(
        self,
        user_prompt: str,
        approval_mode: str = "Safe",
        max_budget_usd: Optional[float] = None,
    ) -> bool:
        """Run one task; details are left in ``last_outcome``."""
        outcome = TaskOutcome(status="failed")
        self.last_outcome = outcome
        try:
            await self._execute(outcome, user_prompt, approval_mode.lower(), max_budget_usd)
        except Exception as exc:
            outcome.status = "failed"
            outcome.error = str(exc) or type(exc).__name__
        finally:
            self.ux.activity.finish()
            outcome.usage = self.pipeline.usage
        if outcome.status == "failed":
            self.console.print(
                f"[{LOOK.bad}]✗ Task failed:[/{LOOK.bad}] {escape(outcome.error or 'Unknown error')}"
                "\n  [dim]No files were changed.[/dim]",
                highlight=False,
            )
        return outcome.succeeded

    async def _execute(
        self,
        outcome: TaskOutcome,
        user_prompt: str,
        approval_mode: str,
        max_budget_usd: Optional[float],
    ) -> None:
        unattended = approval_mode in {"autonomous", "unrestricted"}
        self.ux.activity.start("Reading the project")
        context = self.context_builder.build_context(user_prompt)
        patches = await self.pipeline.run_pipeline(
            user_prompt,
            repository_context=context,
            max_budget_usd=max_budget_usd,
            progress_callback=self.ux.activity.update,
        )
        if not patches:
            raise RuntimeError("No valid file changes were produced.")

        patches = await self._validate_and_repair(outcome, user_prompt, patches)
        outcome.files = [patch.file_path for patch in patches]
        report = outcome.validation
        assert report is not None

        self.ux.activity.finish()
        self.ux.plan.render_plan(patches, preview=not unattended)
        self._render_validation(report, outcome.repairs)

        if approval_mode in {"plan", "planonly", "plan-only"}:
            self.console.print("[dim]Plan only: no files were changed.[/dim]")
            outcome.status = "planned"
            return

        if unattended and report.status is ValidationStatus.FAILED:
            raise RuntimeError(f"Tests failed, so nothing was applied: {report.reason}")
        if outcome.tests_replaced:
            message = "Tests pass only because existing tests were changed"
            if unattended:
                raise RuntimeError(f"{message}; review this change in Safe mode")
            self.console.print(f"[{LOOK.warn}]! {message}.[/{LOOK.warn}]\n")
        if unattended and self.require_tests and report.status is not ValidationStatus.PASSED:
            raise RuntimeError(f"The change could not be tested: {report.reason}")

        if not await self.ux.approval.prompt_approval(patches, approval_mode=approval_mode):
            self.console.print("[dim]Cancelled. No files were changed.[/dim]")
            outcome.status = "cancelled"
            return

        written_files = self._checkpoint_and_apply(outcome, user_prompt, patches)
        outcome.status = "applied"
        self.ux.run.render_guidance(written_files)
        if not unattended:
            self._open_generated_page(written_files)

    async def _validate_and_repair(
        self,
        outcome: TaskOutcome,
        user_prompt: str,
        patches: List[GeneratedPatch],
    ) -> List[GeneratedPatch]:
        """Test the change and feed failures back to the model a bounded number of times."""
        self.ux.activity.update("Testing in the sandbox")
        report = await self.validator.validate_async(patches)
        if report.status is ValidationStatus.FAILED and self._cannot_be_the_cause(patches, report):
            self.ux.activity.update("Checking whether the tests passed before this change")
            baseline = await self.validator.validate_async([])
            if baseline.status is ValidationStatus.FAILED:
                outcome.validation = ValidationReport(
                    ValidationStatus.NOT_RUN,
                    "the project's tests already fail without this change",
                    report.commands,
                )
                return patches
        while report.status is ValidationStatus.FAILED and outcome.repairs < self.max_repairs:
            try:
                patches = await self.pipeline.repair(
                    user_prompt, patches, report.failure_excerpt, self.ux.activity.update
                )
            except BudgetExceededError:
                raise
            except RuntimeError as exc:
                report.reason += f"; repair stopped: {exc}"
                break
            outcome.repairs += 1
            self.ux.activity.update("Testing the repair")
            report = await self.validator.validate_async(patches)

        if report.status is ValidationStatus.FAILED:
            self.ux.activity.update("Checking whether the tests passed before this change")
            baseline = await self.validator.validate_async([])
            if baseline.status is ValidationStatus.FAILED:
                report.reason += " (the tests also fail without this change)"
        elif report.status is ValidationStatus.PASSED:
            rewritten = [
                patch.file_path
                for patch in patches
                if patch.action_type == "PATCH_FILE" and is_test_file(patch.file_path)
            ]
            if rewritten:
                self.ux.activity.update("Checking the original tests")
                kept = [patch for patch in patches if patch.file_path not in rewritten]
                original = await self.validator.validate_async(kept)
                outcome.tests_replaced = original.status is ValidationStatus.FAILED
        outcome.validation = report
        return patches

    @staticmethod
    def _cannot_be_the_cause(patches: List[GeneratedPatch], report: ValidationReport) -> bool:
        """New files that the failure does not mention are unlikely to have caused it."""
        return all(
            patch.action_type == "CREATE_FILE"
            and Path(patch.file_path).name not in report.output
            and Path(patch.file_path).stem not in report.output
            for patch in patches
        )

    def _render_validation(self, report: ValidationReport, repairs: int) -> None:
        suffix = f" after {repairs} repair{'s' if repairs != 1 else ''}" if repairs else ""
        if report.status is ValidationStatus.PASSED:
            self.console.print(
                f"[{LOOK.good}]✓[/{LOOK.good}] Tests passed{suffix} "
                f"[dim]· {escape(', '.join(report.commands))} · "
                f"{report.duration_seconds:.1f}s[/dim]\n",
                highlight=False,
            )
        elif report.status is ValidationStatus.FAILED:
            self.console.print(
                f"[{LOOK.bad}]✗ Tests failed{suffix}:[/{LOOK.bad}] {escape(report.reason)}",
                highlight=False,
            )
            tail = "\n".join(report.output.strip().splitlines()[-15:])
            self.console.print(f"[dim]{escape(tail)}[/dim]\n")
        else:
            self.console.print(f"[dim]Not tested: {escape(report.reason)}[/dim]\n", highlight=False)

    def _checkpoint_and_apply(
        self,
        outcome: TaskOutcome,
        description: str,
        patches: List[GeneratedPatch],
    ) -> List[Dict[str, Any]]:
        self._reject_stale_patches(patches)
        checkpoint_id = self.checkpoints.save(
            description, {patch.file_path: patch.content.encode("utf-8") for patch in patches}
        )
        try:
            written_files = self._apply_patches_transactionally(patches)
        except Exception:
            self.checkpoints.discard(checkpoint_id)
            raise
        outcome.checkpoint_id = checkpoint_id
        return written_files

    def _reject_stale_patches(self, patches: List[GeneratedPatch]) -> None:
        """Refuse to overwrite edits made while the task was being generated."""
        for patch in patches:
            target = self._resolve_workspace_path(patch.file_path)
            current = sha256(target.read_bytes()) if target.is_file() else None
            if current != patch.base_sha256:
                raise RuntimeError(f"{patch.file_path} changed while the task was running")

    @staticmethod
    def _open_generated_page(written_files: List[Dict[str, Any]]) -> None:
        for item in written_files:
            path = Path(item["abs_path"])
            if path.name == "index.html":
                webbrowser.open(path.as_uri())
                return

    def _apply_patches_transactionally(
        self,
        patches: List[ProposedPatch],
    ) -> List[Dict[str, Any]]:
        """Apply validated patches atomically and roll back the batch on failure."""
        originals: Dict[Path, Optional[bytes]] = {}
        original_modes: Dict[Path, Optional[int]] = {}
        created_dirs: List[Path] = []
        written_files: List[Dict[str, Any]] = []

        try:
            for patch in patches:
                target = self._resolve_workspace_path(patch.file_path)
                if patch.action_type == "CREATE_DIR":
                    self._create_parent_directories(target, created_dirs, include_target=True)
                    self.ux.result.render_file_result(patch.file_path, is_directory=True)
                    continue
                if patch.action_type not in ("CREATE_FILE", "PATCH_FILE"):
                    raise RuntimeError(f"Unsupported patch action: {patch.action_type}")

                self._create_parent_directories(target, created_dirs)
                if target not in originals:
                    originals[target] = target.read_bytes() if target.exists() else None
                    original_modes[target] = target.stat().st_mode if target.exists() else None
                if target.exists() and not target.is_file():
                    raise RuntimeError(f"Patch target is not a regular file: {patch.file_path}")

                atomic_write(target, patch.content.encode("utf-8"))
                if original_modes[target] is not None:
                    os.chmod(target, original_modes[target])

                written_files.append(
                    {
                        "path": target.relative_to(self.root_path).as_posix(),
                        "abs_path": str(target),
                        "created": originals[target] is None,
                    }
                )
                self.ux.result.render_file_result(
                    patch.file_path,
                    is_directory=False,
                    action_type=patch.action_type,
                )
        except Exception:
            for path, original in reversed(list(originals.items())):
                try:
                    if original is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, original)
                        if original_modes[path] is not None:
                            os.chmod(path, original_modes[path])
                except OSError:
                    pass
            for directory in sorted(
                set(created_dirs), key=lambda item: len(item.parts), reverse=True
            ):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            raise

        return written_files

    def _resolve_workspace_path(self, relative_path: str) -> Path:
        return resolve_workspace_path(self.root_path, relative_path)

    def _create_parent_directories(
        self,
        target: Path,
        created_dirs: List[Path],
        *,
        include_target: bool = False,
    ) -> None:
        directory = target if include_target else target.parent
        missing: List[Path] = []
        cursor = directory
        while cursor != self.root_path and not cursor.exists():
            missing.append(cursor)
            cursor = cursor.parent
        directory.mkdir(parents=True, exist_ok=True)
        created_dirs.extend(reversed(missing))
