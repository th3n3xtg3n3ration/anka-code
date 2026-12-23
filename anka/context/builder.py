"""Bounded repository context collection for model requests."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

MAX_INDEXED_FILES = 2_000
MAX_TREE_FILES = 100


@dataclass
class RepositoryContext:
    """Dataclass storing indexed repository metadata and structure."""

    root_path: Path
    git_branch: str = "main"
    git_diff: str = ""
    file_tree: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)
    readme_snippet: Optional[str] = None
    file_snippets: Dict[str, str] = field(default_factory=dict)


class WorkspaceContextBuilder:
    """Indexes local repository, git status, tree structure, and languages safely."""

    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path = (root_path or Path.cwd()).resolve()

    def build_context(self, user_prompt: Optional[str] = None) -> RepositoryContext:
        """Scan workspace and construct RepositoryContext object."""
        branch = self._get_git_branch()
        diff = self._get_git_diff()
        files = self._index_files()
        files = self._prioritize_relevant(files, user_prompt)
        files = self._prioritize_mentions(files, user_prompt)
        langs = self._detect_languages(files)
        readme = self._read_readme()
        snippets = self._read_file_snippets(files)

        return RepositoryContext(
            root_path=self.root_path,
            git_branch=branch,
            git_diff=diff,
            file_tree=files[:MAX_TREE_FILES],
            languages=langs,
            readme_snippet=readme,
            file_snippets=snippets,
        )

    def list_files(self, limit: int = 100) -> List[str]:
        """Return bounded workspace paths for UI completion and context selection."""
        if limit < 1:
            return []
        return self._index_files()[:limit]

    def _get_git_branch(self) -> str:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                cwd=self.root_path,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                return result.stdout.strip() or "main"
        except (OSError, subprocess.SubprocessError):
            pass
        return "main"

    def _get_git_diff(self) -> str:
        try:
            result = subprocess.run(
                ["git", "diff", "--stat"],
                capture_output=True,
                text=True,
                cwd=self.root_path,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        return ""

    def _index_files(self) -> List[str]:
        """Return deterministic repository paths, preferring Git's own index."""
        git_files = self._git_files()
        if git_files is not None:
            return git_files[:MAX_INDEXED_FILES]

        ignored = {
            ".git",
            ".anka",
            ".mypy_cache",
            ".pytest_cache",
            ".ruff_cache",
            ".venv",
            "__pycache__",
            "build",
            "dist",
            "node_modules",
            "venv",
        }
        file_list: List[str] = []
        try:
            for root, dirs, files in os.walk(self.root_path):
                dirs[:] = sorted(
                    directory
                    for directory in dirs
                    if directory not in ignored and not directory.startswith(".")
                )
                rel_root = Path(root).relative_to(self.root_path)
                if len(rel_root.parts) > 3:
                    dirs.clear()
                    continue

                for filename in sorted(files):
                    if filename.startswith("."):
                        continue
                    path = rel_root / filename if rel_root.parts else Path(filename)
                    file_list.append(path.as_posix())
                    if len(file_list) >= MAX_INDEXED_FILES:
                        return file_list
        except OSError:
            return file_list

        return file_list

    def _git_files(self) -> Optional[List[str]]:
        try:
            result = subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                capture_output=True,
                cwd=self.root_path,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None

        paths = []
        for raw_path in result.stdout.split(b"\0"):
            if not raw_path:
                continue
            try:
                path = raw_path.decode("utf-8")
            except UnicodeDecodeError:
                continue
            parts = Path(path).parts
            if not any(part.startswith(".") for part in parts):
                paths.append(Path(path).as_posix())
        return sorted(paths)

    def _detect_languages(self, files: List[str]) -> List[str]:
        langs = set()
        for f in files:
            if f.endswith(".py"):
                langs.add("Python")
            elif f.endswith(".ts") or f.endswith(".tsx"):
                langs.add("TypeScript")
            elif f.endswith(".js") or f.endswith(".jsx"):
                langs.add("JavaScript")
            elif f.endswith(".rs"):
                langs.add("Rust")
            elif f.endswith(".go"):
                langs.add("Go")
            elif f.endswith(".html") or f.endswith(".css"):
                langs.add("Web (HTML/CSS)")
        return sorted(list(langs)) or ["Python"]

    def _read_readme(self) -> Optional[str]:
        for name in ["README.md", "readme.md", "README.txt"]:
            readme_file = self.root_path / name
            if readme_file.exists():
                try:
                    with open(readme_file, "r", encoding="utf-8") as f:
                        return f.read(500)
                except Exception:
                    pass
        return None

    def _read_file_snippets(self, files: List[str]) -> Dict[str, str]:
        """Read a bounded, text-only sample of repository files for generation context."""
        text_suffixes = {
            ".py",
            ".js",
            ".jsx",
            ".ts",
            ".tsx",
            ".go",
            ".rs",
            ".java",
            ".cs",
            ".html",
            ".css",
            ".scss",
            ".json",
            ".yaml",
            ".yml",
            ".toml",
            ".md",
        }
        snippets: Dict[str, str] = {}
        total_chars = 0
        max_total_chars = 20_000

        for relative_path in files:
            path = self.root_path / relative_path
            if path.suffix.lower() not in text_suffixes:
                continue
            try:
                if not path.is_file() or path.stat().st_size > 100_000:
                    continue
                content = path.read_text(encoding="utf-8")[:4_000]
            except (OSError, UnicodeError):
                continue
            if total_chars + len(content) > max_total_chars:
                remaining = max_total_chars - total_chars
                if remaining <= 0:
                    break
                content = content[:remaining]
            snippets[relative_path] = content
            total_chars += len(content)
            if total_chars >= max_total_chars:
                break
        return snippets

    def _prioritize_relevant(self, files: List[str], user_prompt: Optional[str]) -> List[str]:
        """Rank files named by the request first, then files with uncommitted changes."""
        words = {
            word for word in re.findall(r"[^\W_]+", (user_prompt or "").lower()) if len(word) > 2
        }
        changed = self._changed_files()

        def rank(path: str) -> int:
            tokens = set(re.findall(r"[^\W_]+", path.lower()))
            return -(2 * len(words & tokens) + (path in changed))

        return sorted(files, key=rank)

    def _changed_files(self) -> Set[str]:
        try:
            result = subprocess.run(
                ["git", "diff", "--name-only", "--relative", "-z"],
                capture_output=True,
                cwd=self.root_path,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return set()
        return set(result.stdout.decode("utf-8", errors="replace").split("\0")) - {""}

    @staticmethod
    def _prioritize_mentions(files: List[str], user_prompt: Optional[str]) -> List[str]:
        """Move valid @file mentions to the front without expanding repository scope."""
        if not user_prompt:
            return files
        available = set(files)
        mentioned: List[str] = []
        for raw_path in re.findall(r"(?<!\S)@([^\s]+)", user_prompt):
            normalized = raw_path.rstrip(".,;:!?)]}").replace("\\", "/")
            if normalized in available and normalized not in mentioned:
                mentioned.append(normalized)
        if not mentioned:
            return files
        mentioned_set = set(mentioned)
        return mentioned + [path for path in files if path not in mentioned_set]
