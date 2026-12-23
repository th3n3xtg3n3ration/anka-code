"""
V2 Project Generation Architecture - Multi-Stage Generation Pipeline
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Dict, List, Optional

from anka.context.builder import RepositoryContext, WorkspaceContextBuilder
from anka.gateway import AIGateway, MeteredGateway, TaskUsage
from anka.generation.queue import SingleFileCodeGenerator
from anka.generation.reviewer import CodeReviewer
from anka.generation.spec import FileTreeGenerator, IntentAnalyzer, ProjectSpecification
from anka.workspace import resolve_workspace_path


@dataclass
class GeneratedPatch:
    """Represents a generated patch in V2 pipeline."""

    target_dir: Path
    action_type: str
    file_path: str
    content: str
    description: str
    # Hash of the file the model was shown; None when the file did not exist.
    base_sha256: Optional[str] = None
    original: str = ""


def is_test_file(file_path: str) -> bool:
    """Recognize the usual test file layouts for the supported ecosystems."""
    path = Path(file_path)
    name = path.name.lower()
    return (
        name.startswith("test_")
        or name == "conftest.py"
        or path.stem.lower().endswith(("_test", ".test", ".spec"))
        or any(part.lower() in {"tests", "test", "__tests__"} for part in path.parts[:-1])
    )


class V2ProjectPipeline:
    """Orchestrates 6-Step Multi-Stage Project Generation Pipeline.

    Step 1: Intent Analyzer
    Step 2: Architecture Planner
    Step 3: File Tree Generator
    Step 4: File Generation Queue (One file per LLM call)
    Step 5: Code Reviewer
    Step 6: Patch Builder
    """

    def __init__(
        self,
        gateway: AIGateway,
        root_path: Optional[Path] = None,
        model_name: Optional[str] = None,
    ) -> None:
        self.gateway = MeteredGateway(gateway, model_name)
        self.root_path = (root_path or Path.cwd()).resolve()
        self.intent_analyzer = IntentAnalyzer(self.gateway)
        self.tree_generator = FileTreeGenerator(self.gateway)
        self.code_generator = SingleFileCodeGenerator(self.gateway)
        self.reviewer = CodeReviewer()
        self._spec: Optional[ProjectSpecification] = None
        self._repository_files: Dict[str, str] = {}

    @property
    def usage(self) -> TaskUsage:
        """Return what the current task has consumed so far."""
        return self.gateway.usage

    async def run_pipeline(
        self,
        user_prompt: str,
        repository_context: Optional[RepositoryContext] = None,
        max_budget_usd: Optional[float] = None,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> List[GeneratedPatch]:
        """Execute multi-stage code generation pipeline sequentially."""
        progress = progress_callback or (lambda _message: None)
        self.gateway.start_task(max_budget_usd)
        context_text = self._format_repository_context(repository_context)
        self._repository_files = repository_context.file_snippets if repository_context else {}

        progress("Analyzing request")
        spec = await self.intent_analyzer.analyze(user_prompt, context_text)
        self._spec = spec

        progress("Planning changes")
        file_tree_info = await self.tree_generator.generate_file_tree(
            user_prompt,
            spec,
            context_text,
        )

        patches: Dict[str, GeneratedPatch] = {}
        if spec.change_mode == "modify":
            self._correct_paths(file_tree_info)
        for index, file_info in enumerate(file_tree_info, start=1):
            target_path = resolve_workspace_path(self.root_path, file_info["path"])
            rel_path = Path(file_info["path"].strip()).as_posix()
            if rel_path == spec.project_name or rel_path in patches or target_path.is_dir():
                continue

            progress(f"Generating {rel_path} ({index}/{len(file_tree_info)})")
            original = target_path.read_bytes() if target_path.is_file() else None
            original_text = self._decode(rel_path, original)
            content = await self._generate_valid_file(
                user_prompt,
                {**file_info, "path": rel_path},
                {path: patch.content for path, patch in patches.items()},
                progress,
                current_content=original_text,
            )
            patches[rel_path] = GeneratedPatch(
                target_dir=target_path.parent,
                action_type="CREATE_FILE" if original is None else "PATCH_FILE",
                file_path=rel_path,
                content=content,
                description=file_info.get("description", "Generated module"),
                base_sha256=None if original is None else hashlib.sha256(original).hexdigest(),
                original=original_text or "",
            )

        return list(patches.values())

    def _correct_paths(self, file_tree_info: List[Dict[str, str]]) -> None:
        """Map an invented location of an existing file back to the real one.

        Models tend to answer "calc/calc.py" for "calc.py". Only a path whose
        directory does not exist and whose name is unique is corrected.
        """
        by_name: Dict[str, List[str]] = {}
        for path in WorkspaceContextBuilder(self.root_path).list_files(limit=2_000):
            by_name.setdefault(Path(path).name, []).append(path)
        for file_info in file_tree_info:
            planned = Path(file_info["path"])
            existing = by_name.get(planned.name, [])
            if (
                len(existing) == 1
                and planned.name != "__init__.py"
                and not (self.root_path / planned.parent).exists()
            ):
                file_info["path"] = existing[0]

    async def repair(
        self,
        user_prompt: str,
        patches: List[GeneratedPatch],
        failure_output: str,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> List[GeneratedPatch]:
        """Regenerate the files implicated in a failed validation run.

        Test files that existed before the task are never rewritten here: making
        an existing test agree with broken code is not a repair.
        """
        if self._spec is None:
            raise RuntimeError("repair requires a completed pipeline run")
        progress = progress_callback or (lambda _message: None)
        candidates = [
            patch
            for patch in patches
            if patch.action_type == "CREATE_FILE" or not is_test_file(patch.file_path)
        ]
        mentioned = [patch for patch in candidates if patch.file_path in failure_output]
        # A traceback often names only the test, so always include non-test sources.
        targets = {patch.file_path for patch in mentioned} | {
            patch.file_path for patch in candidates if not is_test_file(patch.file_path)
        }
        if not targets:
            raise RuntimeError("Validation failed only in existing tests; nothing safe to repair")

        contents = {patch.file_path: patch.content for patch in patches}
        repaired: List[GeneratedPatch] = []
        for patch in patches:
            if patch.file_path not in targets:
                repaired.append(patch)
                continue
            progress(f"Repairing {patch.file_path}")
            content = await self._generate_valid_file(
                user_prompt,
                {"path": patch.file_path, "description": patch.description},
                contents,
                progress,
                previous_content=patch.content,
                validation_error=failure_output,
            )
            contents[patch.file_path] = content
            repaired.append(replace(patch, content=content))
        if [patch.content for patch in repaired] == [patch.content for patch in patches]:
            raise RuntimeError("the model repeated the rejected code")
        return repaired

    async def _generate_valid_file(
        self,
        user_prompt: str,
        file_info: Dict[str, str],
        generated_files: Dict[str, str],
        progress: Callable[[str], None],
        *,
        current_content: Optional[str] = None,
        previous_content: Optional[str] = None,
        validation_error: Optional[str] = None,
    ) -> str:
        """Generate one file, allowing a single correction of a syntax error."""
        assert self._spec is not None
        rel_path = file_info["path"]
        # A model that just gave a wrong answer needs some room to give another.
        temperature = 0.2 if previous_content is None else 0.6
        for attempt in range(2):
            content = await self.code_generator.generate_single_file(
                user_prompt=user_prompt,
                spec=self._spec,
                target_file_info=file_info,
                existing_files=generated_files,
                repository_files=self._repository_files,
                previous_content=previous_content,
                validation_error=validation_error,
                current_content=current_content,
                temperature=temperature,
            )
            is_valid, validation_error = self.reviewer.review_file_with_feedback(rel_path, content)
            if is_valid:
                return content
            previous_content = content
            temperature = 0.6
            if attempt == 0:
                progress(f"Refining {rel_path}")
        raise RuntimeError(
            f"Generated file '{rel_path}' failed validation twice: {validation_error}"
        )

    @staticmethod
    def _decode(rel_path: str, original: Optional[bytes]) -> Optional[str]:
        if original is None:
            return None
        try:
            return original.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeError(f"{rel_path} is not a UTF-8 text file") from exc

    @staticmethod
    def _format_repository_context(context: Optional[RepositoryContext]) -> str:
        if context is None:
            return ""
        tree = "\n".join(f"- {path}" for path in context.file_tree) or "- Empty repository"
        return (
            f"Branch: {context.git_branch}\n"
            f"Languages: {', '.join(context.languages)}\n"
            f"Git diff summary: {context.git_diff or 'clean or unavailable'}\n"
            f"README excerpt: {context.readme_snippet or 'none'}\n"
            f"Files:\n{tree}"
        )[:12_000]
