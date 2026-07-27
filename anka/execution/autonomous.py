"""
Pure Dynamic V2 Pipeline Autonomous Executor for Anka AIOS (Zero Hardcoding & Zero Keyword Fallbacks)
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from rich.console import Console

from anka.cli.credentials import CredentialManager
from anka.cli.ui import UXRenderer
from anka.context.builder import WorkspaceContextBuilder
from anka.gateway import AIGateway
from anka.generation.pipeline import V2ProjectPipeline


@dataclass
class ProposedPatch:
    """Represents a set of proposed file/directory modifications."""

    target_dir: Path
    action_type: str  # "CREATE_DIR", "CREATE_FILE", "PATCH_FILE"
    file_path: str
    content: str
    description: str


class AutonomousExecutor:
    """Orchestrates workspace indexing, V2 multi-stage LLM generation, and disk patch execution."""

    def __init__(
        self,
        root_path: Optional[Path] = None,
        console: Optional[Console] = None,
        gateway: Optional[AIGateway] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
    ) -> None:
        self.root_path = (root_path or Path.cwd()).resolve()
        self.console = console or Console()
        self.ux = UXRenderer(self.console, input_reader=input_reader)
        self.cred_mgr = CredentialManager()
        self.gateway = gateway or AIGateway(credential_manager=self.cred_mgr)
        self.context_builder = WorkspaceContextBuilder(self.root_path)
        self.pipeline = V2ProjectPipeline(self.gateway, self.root_path)

    async def execute_autonomous_task(
        self,
        user_prompt: str,
        approval_mode: str = "Safe",
        max_budget_usd: Optional[float] = None,
    ) -> bool:
        """Orchestrate autonomous task execution asynchronously via V2 Multi-Stage Pipeline."""
        # 1. Inspect the target workspace.
        self.ux.activity.start("Inspecting workspace")
        ctx = self.context_builder.build_context(user_prompt)

        # 2. Plan, generate, and validate proposed changes.
        await asyncio.sleep(0.05)

        patches: List[ProposedPatch] = []
        try:
            v2_patches = await self.pipeline.run_pipeline(
                user_prompt,
                repository_context=ctx,
                max_budget_usd=max_budget_usd,
                progress_callback=self.ux.activity.update,
            )
            for p in v2_patches:
                patches.append(
                    ProposedPatch(
                        target_dir=p.target_dir,
                        action_type=p.action_type,
                        file_path=p.file_path,
                        content=p.content,
                        description=p.description,
                    )
                )
        except Exception as e:
            self.ux.activity.finish()
            self.console.print(
                "\n[bold red]Task failed[/bold red]"
                f"\n  [red]{str(e)}[/red]"
                "\n  [dim]No files were changed.[/dim]\n"
            )
            return False

        self.ux.activity.finish()

        if not patches:
            self.console.print(
                "\n[bold red]Task failed[/bold red]"
                "\n  [red]No valid file changes were produced.[/red]"
                "\n  [dim]No files were changed.[/dim]\n"
            )
            return False

        # 3. Render Minimal Plan
        self.ux.plan.render_plan(patches)

        if approval_mode.lower() in {"plan", "planonly", "plan-only"}:
            self.console.print("  [dim]Plan complete. No files were changed.[/dim]\n")
            return True

        # 4. Minimal Approval
        approved = await self.ux.approval.prompt_approval(
            patches,
            approval_mode=approval_mode,
        )

        if not approved:
            self.console.print("[yellow]Cancelled[/yellow] [dim]No files were changed.[/dim]\n")
            return False

        # 5. Real Tool Execution & Compact Result Checkmarks
        self.ux.activity.start("Applying approved changes")
        try:
            written_files = self._apply_patches_transactionally(patches)
        except Exception as exc:
            self.ux.activity.finish()
            self.console.print(
                "\n[bold red]Could not apply changes[/bold red]"
                f"\n  [red]{exc}[/red]"
                "\n  [dim]Partial writes were rolled back.[/dim]\n"
            )
            return False

        self.ux.activity.finish()

        # 6. Render Run & Open Guidance
        self.ux.run.render_guidance(written_files)

        # 7. Auto-open index.html in browser if present
        if written_files:
            target_dir_abs = Path(written_files[0]["abs_path"]).parent
            html_file = target_dir_abs / "index.html"
            if html_file.exists():
                try:
                    subprocess.run(["open", str(html_file)], check=False)
                except Exception:
                    pass
        return True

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

                self._atomic_write(target, patch.content.encode("utf-8"))
                if original_modes[target] is not None:
                    os.chmod(target, original_modes[target])

                file_size = len(patch.content.encode("utf-8"))
                size_str = f"{file_size / 1024:.1f} KB" if file_size >= 1024 else f"{file_size} B"
                written_files.append(
                    {
                        "path": target.relative_to(self.root_path).as_posix(),
                        "abs_path": str(target),
                        "size_str": size_str,
                    }
                )
                self.ux.result.render_file_result(
                    patch.file_path,
                    is_directory=False,
                    file_size_str=size_str,
                    action_type=patch.action_type,
                )
        except Exception:
            for path, original in reversed(list(originals.items())):
                try:
                    if original is None:
                        path.unlink(missing_ok=True)
                    else:
                        self._atomic_write(path, original)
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
        path = Path(str(relative_path).strip())
        if not str(relative_path).strip() or path.is_absolute() or ".." in path.parts:
            raise RuntimeError(f"Unsafe patch path: {relative_path!r}")
        if path.parts and path.parts[0] in {".git", ".anka"}:
            raise RuntimeError(f"Protected patch path: {relative_path!r}")

        target = (self.root_path / path).resolve(strict=False)
        try:
            target.relative_to(self.root_path)
        except ValueError as exc:
            raise RuntimeError(f"Patch path escapes workspace: {relative_path!r}") from exc
        return target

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

    @staticmethod
    def _atomic_write(target: Path, data: bytes) -> None:
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{target.name}.anka-",
            dir=str(target.parent),
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
