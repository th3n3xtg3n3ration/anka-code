"""
V2 Project Generation Architecture - Multi-Stage Generation Pipeline
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Dict, Any, Optional

from anka.gateway import AIGateway
from anka.generation.spec import IntentAnalyzer, FileTreeGenerator, ProjectSpecification
from anka.generation.queue import SingleFileCodeGenerator
from anka.generation.reviewer import CodeReviewer
from anka.context.builder import RepositoryContext


@dataclass
class GeneratedPatch:
    """Represents a generated patch in V2 pipeline."""

    target_dir: Path
    action_type: str
    file_path: str
    content: str
    description: str


class V2ProjectPipeline:
    """Orchestrates 6-Step Multi-Stage Project Generation Pipeline.

    Step 1: Intent Analyzer
    Step 2: Architecture Planner
    Step 3: File Tree Generator
    Step 4: File Generation Queue (One file per LLM call)
    Step 5: Code Reviewer
    Step 6: Patch Builder
    """

    def __init__(self, gateway: AIGateway, root_path: Optional[Path] = None) -> None:
        self.gateway = gateway
        self.root_path = root_path or Path.cwd()
        self.intent_analyzer = IntentAnalyzer(self.gateway)
        self.tree_generator = FileTreeGenerator(self.gateway)
        self.code_generator = SingleFileCodeGenerator(self.gateway)
        self.reviewer = CodeReviewer()

    async def run_pipeline(
        self,
        user_prompt: str,
        repository_context: Optional[RepositoryContext] = None,
        max_budget_usd: Optional[float] = None,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> List[GeneratedPatch]:
        """Execute multi-stage code generation pipeline sequentially."""
        progress = progress_callback or (lambda _message: None)
        if max_budget_usd is not None and max_budget_usd <= 0:
            raise ValueError("max_budget_usd must be greater than zero")
        spent_usd = 0.0

        def charge(cost_usd: float) -> None:
            nonlocal spent_usd
            spent_usd += max(0.0, cost_usd)
            if max_budget_usd is not None and spent_usd > max_budget_usd:
                raise RuntimeError(
                    f"Task budget exceeded: spent ${spent_usd:.4f} "
                    f"of ${max_budget_usd:.4f}"
                )

        context_text = self._format_repository_context(repository_context)
        repository_files = repository_context.file_snippets if repository_context else {}

        # Step 1 & 2: Intent Analysis & Architecture Specification
        progress("Analyzing request")
        spec = await self.intent_analyzer.analyze(user_prompt, context_text)
        charge(self.intent_analyzer.last_cost_usd)

        # Step 3: File Tree Metadata Generation
        progress("Planning changes")
        file_tree_info = await self.tree_generator.generate_file_tree(
            user_prompt,
            spec,
            context_text,
        )
        charge(self.tree_generator.last_cost_usd)

        # Step 4 & 5: Sequential Single-File Code Generation & Review
        patches: List[GeneratedPatch] = []
        generated_files: Dict[str, str] = {}

        for index, file_info in enumerate(file_tree_info, start=1):
            rel_path = self._validate_relative_path(file_info.get("path", ""))
            if not rel_path or rel_path == spec.project_name:
                continue

            # Query LLM for this SINGLE file
            progress(f"Generating {rel_path} ({index}/{len(file_tree_info)})")
            content = await self.code_generator.generate_single_file(
                user_prompt=user_prompt,
                spec=spec,
                target_file_info=file_info,
                existing_files=generated_files,
                repository_files=repository_files,
            )
            charge(self.code_generator.last_cost_usd)

            # Review syntax
            is_valid, validation_error = self.reviewer.review_file_with_feedback(rel_path, content)
            if not is_valid:
                # One-time retry with the exact validation failure and previous output.
                progress(f"Refining {rel_path}")
                content = await self.code_generator.generate_single_file(
                    user_prompt=user_prompt,
                    spec=spec,
                    target_file_info=file_info,
                    existing_files=generated_files,
                    repository_files=repository_files,
                    previous_content=content,
                    validation_error=validation_error,
                )
                charge(self.code_generator.last_cost_usd)
                is_valid, validation_error = self.reviewer.review_file_with_feedback(rel_path, content)
                if not is_valid:
                    raise RuntimeError(
                        f"Generated file '{rel_path}' failed validation twice: {validation_error}"
                    )

            generated_files[rel_path] = content

            target_path = self.root_path / rel_path
            action_type = "PATCH_FILE" if target_path.is_file() else "CREATE_FILE"
            patches.append(
                GeneratedPatch(
                    target_dir=target_path.parent,
                    action_type=action_type,
                    file_path=rel_path,
                    content=content,
                    description=file_info.get("description", "Generated module"),
                )
            )

        return patches

    def _validate_relative_path(self, value: str) -> str:
        path = Path(str(value).strip())
        if not str(value).strip() or path.is_absolute() or ".." in path.parts:
            raise RuntimeError(f"Generated an unsafe file path: {value!r}")
        if path.parts and path.parts[0] in {".git", ".anka"}:
            raise RuntimeError(f"Generated a protected file path: {value!r}")
        resolved_root = self.root_path.resolve()
        resolved_path = (resolved_root / path).resolve(strict=False)
        try:
            resolved_path.relative_to(resolved_root)
        except ValueError as exc:
            raise RuntimeError(f"Generated path escapes workspace: {value!r}") from exc
        return path.as_posix()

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
