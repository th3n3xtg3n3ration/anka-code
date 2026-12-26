# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Workspace Intelligence & Project Auto-Detector Subsystem
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from anka.execution.process import GIT


@dataclass
class WorkspaceContext:
    """Captured workspace metadata and project environmental attributes."""

    root_path: Path
    git_branch: str = "main"
    git_clean: bool = True
    primary_language: str = "Unknown"
    detected_frameworks: List[str] = field(default_factory=list)
    has_docker: bool = False
    has_kubernetes: bool = False
    has_ci_cd: bool = False


class WorkspaceDetector:
    """Auto-detects languages, package managers, git branch, and infrastructure markers."""

    def __init__(self, target_dir: Optional[Path] = None) -> None:
        self.target_dir = target_dir or Path.cwd()

    def detect(self) -> WorkspaceContext:
        ctx = WorkspaceContext(root_path=self.target_dir)

        # 1. Git Detection (asking Git also handles worktrees and subdirectories)
        try:
            status = subprocess.run(
                [*GIT, "status", "--porcelain=v1", "--branch"],
                cwd=self.target_dir,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
            lines = status.stdout.splitlines() if status.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            lines = []
        ctx.git_branch = "no git"
        if lines:
            name = lines[0][3:].split("...")[0]
            ctx.git_branch = name.replace("No commits yet on ", "").replace(" (no branch)", "")
            ctx.git_clean = len(lines) == 1

        # 2. Language & Framework Detection
        if (
            (self.target_dir / "pyproject.toml").exists()
            or (self.target_dir / "requirements.txt").exists()
            or (self.target_dir / "anka").exists()
            or any(self.target_dir.glob("*.py"))
        ):
            ctx.primary_language = "Python"
            ctx.detected_frameworks.append("uv/pip")
        elif (self.target_dir / "package.json").exists():
            ctx.primary_language = "TypeScript/Node"
            ctx.detected_frameworks.append("npm/yarn")
        elif (self.target_dir / "Cargo.toml").exists():
            ctx.primary_language = "Rust"
            ctx.detected_frameworks.append("cargo")
        elif (self.target_dir / "go.mod").exists():
            ctx.primary_language = "Go"
            ctx.detected_frameworks.append("go modules")

        # 3. Infra Detection
        if (self.target_dir / "Dockerfile").exists() or (
            self.target_dir / "docker-compose.yml"
        ).exists():
            ctx.has_docker = True
        if (self.target_dir / "k8s").exists() or (self.target_dir / "helm").exists():
            ctx.has_kubernetes = True
        if (self.target_dir / ".github").exists():
            ctx.has_ci_cd = True

        return ctx
