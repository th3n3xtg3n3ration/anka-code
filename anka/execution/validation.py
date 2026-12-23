"""Run a project's own tests against proposed changes before they are applied."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, List, Optional, Sequence

from anka.execution.isolation import CommandResult, isolation_available, run_isolated
from anka.generation.pipeline import is_test_file
from anka.workspace import resolve_workspace_path

MAX_COPY_BYTES = 500 * 1024 * 1024
# Dependency directories are linked, not copied; the sandbox keeps them read-only.
LINKED_DIRECTORIES = ("node_modules", ".venv", "venv")
IGNORED_DIRECTORIES = {
    ".git",
    ".anka",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    *LINKED_DIRECTORIES,
}
PYTEST_NO_TESTS = 5


class ValidationStatus(str, Enum):
    """NOT_RUN is deliberately distinct from PASSED."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


@dataclass
class ValidationReport:
    """What was executed against the proposed change, and what happened."""

    status: ValidationStatus
    reason: str = ""
    commands: List[str] = field(default_factory=list)
    output: str = ""
    duration_seconds: float = 0.0

    @property
    def failure_excerpt(self) -> str:
        """Return the tail of the output, where test runners summarize failures."""
        return self.output[-8_000:]


@dataclass
class _Command:
    label: str
    argv: List[str]
    no_tests_code: Optional[int] = None


class WorkspaceValidator:
    """Copy the workspace, apply a change there, and run its tests in isolation."""

    def __init__(
        self,
        root_path: Path,
        commands: Sequence[str] = (),
        timeout_seconds: float = 300.0,
    ) -> None:
        self.root_path = root_path.resolve()
        self.commands = list(commands)
        self.timeout_seconds = timeout_seconds
        self._cancelled = threading.Event()

    async def validate_async(self, patches: Sequence[Any]) -> ValidationReport:
        """Validate off the event loop, stopping the test process on cancellation."""
        self._cancelled.clear()
        try:
            return await asyncio.to_thread(self.validate, patches)
        except asyncio.CancelledError:
            self._cancelled.set()
            raise

    def validate(self, patches: Sequence[Any]) -> ValidationReport:
        """Validate patches; pass an empty sequence to test the workspace as it is.

        A patch whose content is None removes the file.
        """
        if not isolation_available():
            return ValidationReport(
                ValidationStatus.NOT_RUN, "no sandbox is available on this system"
            )
        with tempfile.TemporaryDirectory(prefix="anka-validate-") as directory:
            scratch = Path(directory).resolve()
            project = scratch / "project"
            project.mkdir()
            try:
                self._copy_workspace(project)
            except (OSError, RuntimeError) as exc:
                return ValidationReport(ValidationStatus.NOT_RUN, f"could not copy: {exc}")
            for patch in patches:
                target = resolve_workspace_path(project, patch.file_path)
                if patch.content is None:
                    target.unlink(missing_ok=True)
                    continue
                if isinstance(patch.content, bytes):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(patch.content)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(patch.content, encoding="utf-8")

            commands = self._detect_commands(project)
            if not commands:
                reason = "no runnable tests were found"
                if self._has_python_tests(project):
                    needed = " and ".join(self._pytest_modules(project))
                    reason = f"no Python with {needed} was found; create a .venv for the project"
                return ValidationReport(ValidationStatus.NOT_RUN, reason)
            return self._run(commands, project, scratch)

    def _run(self, commands: List[_Command], project: Path, scratch: Path) -> ValidationReport:
        report = ValidationReport(ValidationStatus.NOT_RUN, "no tests were collected")
        env = {"PYTHONPATH": os.pathsep.join([str(project / "src"), str(project)])}
        for command in commands:
            result = run_isolated(
                command.argv, project, scratch, self.timeout_seconds, env, self._cancelled
            )
            report.commands.append(command.label)
            report.output += f"$ {command.label}\n{result.output}\n"
            report.duration_seconds += result.duration_seconds
            if command.no_tests_code is not None and result.returncode == command.no_tests_code:
                continue
            if result.returncode != 0:
                report.status = ValidationStatus.FAILED
                report.reason = self._describe_failure(command, result)
                return report
            report.status = ValidationStatus.PASSED
            report.reason = ""
        return report

    def _describe_failure(self, command: _Command, result: CommandResult) -> str:
        if result.timed_out:
            return f"{command.label} exceeded {self.timeout_seconds:.0f}s"
        return f"{command.label} exited with code {result.returncode}"

    def _detect_commands(self, project: Path) -> List[_Command]:
        if self.commands:
            return [_Command(value, shlex.split(value)) for value in self.commands]

        detected: List[_Command] = []
        if self._has_python_tests(project):
            python = self._find_python_with_pytest(self._pytest_modules(project))
            if python:
                detected.append(
                    _Command(
                        "pytest",
                        [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                        no_tests_code=PYTEST_NO_TESTS,
                    )
                )
        if self._has_npm_tests(project) and shutil.which("npm"):
            detected.append(_Command("npm test", ["npm", "test", "--silent"]))
        return detected

    @staticmethod
    def _has_python_tests(project: Path) -> bool:
        for root, directories, files in os.walk(project):
            directories[:] = [name for name in directories if name not in IGNORED_DIRECTORIES]
            relative = Path(root).relative_to(project)
            if any(
                name.endswith(".py")
                and name != "conftest.py"
                and is_test_file((relative / name).as_posix())
                for name in files
            ):
                return True
        return False

    @staticmethod
    def _has_npm_tests(project: Path) -> bool:
        try:
            manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
            script = manifest.get("scripts", {}).get("test", "")
        except (OSError, ValueError, AttributeError):
            return False
        return bool(script) and "no test specified" not in script

    @staticmethod
    def _pytest_modules(project: Path) -> List[str]:
        """Return what the tests need to run at all.

        An interpreter without the project's pytest plugin fails every async
        test, which would be blamed on the change being tested.
        """
        declared = ""
        for name in ("pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini"):
            try:
                declared += (project / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
        for path in project.glob("requirements*.txt"):
            declared += path.read_text(encoding="utf-8", errors="replace")
        uses_asyncio = "asyncio_mode" in declared or "pytest-asyncio" in declared
        return ["pytest", "pytest_asyncio"] if uses_asyncio else ["pytest"]

    def _find_python_with_pytest(self, modules: Sequence[str] = ("pytest",)) -> Optional[str]:
        candidates = [
            str(self.root_path / directory / "bin" / "python") for directory in (".venv", "venv")
        ]
        candidates += [shutil.which("python3") or "", sys.executable]
        for candidate in candidates:
            if not candidate or not Path(candidate).exists():
                continue
            try:
                probe = subprocess.run(
                    [candidate, "-I", "-c", f"import {', '.join(modules)}"],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if probe.returncode == 0:
                return candidate
        return None

    def _copy_workspace(self, destination: Path) -> None:
        copied = 0
        for relative in self._workspace_files():
            source = self.root_path / relative
            # A link could point at private files outside the workspace.
            if source.is_symlink() or not source.is_file():
                continue
            copied += source.stat().st_size
            if copied > MAX_COPY_BYTES:
                raise RuntimeError("workspace is larger than 500 MB")
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        for name in LINKED_DIRECTORIES:
            source = self.root_path / name
            if source.is_dir() and not (destination / name).exists():
                (destination / name).symlink_to(source.resolve())

    def _workspace_files(self) -> List[Path]:
        """List files, leaving out whatever Git ignores (such as .env)."""
        try:
            listing = subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                cwd=self.root_path,
                capture_output=True,
                timeout=30,
                check=False,
            )
            if listing.returncode == 0:
                return [Path(os.fsdecode(raw)) for raw in listing.stdout.split(b"\0") if raw]
        except (OSError, subprocess.SubprocessError):
            pass
        files: List[Path] = []
        for root, directories, names in os.walk(self.root_path):
            directories[:] = [name for name in directories if name not in IGNORED_DIRECTORIES]
            files.extend(
                (Path(root) / name).relative_to(self.root_path)
                for name in names
                if not name.startswith(".env")
            )
        return files
