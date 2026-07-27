"""
Anka Workspace Context Builder & Repository Indexer (Milestone 5)
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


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
        self.root_path = root_path or Path.cwd()

    def build_context(self) -> RepositoryContext:
        """Scan workspace and construct RepositoryContext object."""
        branch = self._get_git_branch()
        diff = self._get_git_diff()
        files = self._index_files()
        langs = self._detect_languages(files)
        readme = self._read_readme()
        snippets = self._read_file_snippets(files)

        return RepositoryContext(
            root_path=self.root_path,
            git_branch=branch,
            git_diff=diff,
            file_tree=files[:30],  # Top 30 files
            languages=langs,
            readme_snippet=readme,
            file_snippets=snippets,
        )

    def _get_git_branch(self) -> str:
        try:
            res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, cwd=self.root_path, timeout=1)
            return res.stdout.strip() or "main"
        except Exception:
            return "main"

    def _get_git_diff(self) -> str:
        try:
            res = subprocess.run(["git", "diff", "--stat"], capture_output=True, text=True, cwd=self.root_path, timeout=1)
            return res.stdout.strip()
        except Exception:
            return ""

    def _index_files(self) -> List[str]:
        file_list = []
        ignore_dirs = {
            ".git", ".pyenv", "__pycache__", "node_modules", ".venv", "venv",
            "Library", "Downloads", "Desktop", "Documents", "Pictures", "Movies", ".Trash", ".gemini"
        }
        max_files = 100

        try:
            for root, dirs, files in os.walk(self.root_path):
                dirs[:] = [d for d in dirs if d not in ignore_dirs and not d.startswith(".")]
                rel_root = Path(root).relative_to(self.root_path)

                # Limit depth to 3 levels max
                if len(rel_root.parts) > 3:
                    dirs.clear()
                    continue

                for f in files:
                    if f.startswith("."):
                        continue
                    rel_path = str(rel_root / f) if str(rel_root) != "." else f
                    file_list.append(rel_path)
                    if len(file_list) >= max_files:
                        return file_list
        except Exception:
            pass

        return file_list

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
            ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".cs",
            ".html", ".css", ".scss", ".json", ".yaml", ".yml", ".toml", ".md",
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
