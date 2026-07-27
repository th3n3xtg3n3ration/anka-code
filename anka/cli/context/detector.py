"""
Workspace Intelligence & Project Auto-Detector Subsystem
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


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

        # 1. Git Detection
        git_dir = self.target_dir / ".git"
        if git_dir.exists():
            head_file = git_dir / "HEAD"
            if head_file.exists():
                try:
                    head_content = head_file.read_text().strip()
                    if head_content.startswith("ref: refs/heads/"):
                        ctx.git_branch = head_content.replace("ref: refs/heads/", "")
                except Exception:
                    pass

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
