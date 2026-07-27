"""
Anka Builtin Tool - Filesystem Operations
"""

import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from anka.tools.base import BaseTool, ToolResult


class FilesystemTool(BaseTool):
    """Provides read/write file operations."""

    def __init__(self, root_path: Path | None = None) -> None:
        super().__init__(
            name="filesystem",
            description="Reads from and writes to files on the local filesystem.",
        )
        self.root_path = (root_path or Path.cwd()).resolve()

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "write", "list"]},
                "path": {
                    "type": "string",
                    "description": "Path inside the configured workspace root.",
                },
                "content": {
                    "type": "string",
                    "description": "Content to write (for write action).",
                },
            },
            "required": ["action", "path"],
        }

    async def execute(self, **kwargs: Any) -> ToolResult:
        action = kwargs.get("action")
        raw_path = kwargs.get("path", "")
        content = kwargs.get("content", "")

        try:
            path = self._resolve_path(raw_path)
            if action == "read":
                if not path.is_file():
                    return ToolResult(
                        success=False, output="", error=f"File '{raw_path}' does not exist"
                    )
                data = path.read_text(encoding="utf-8")
                return ToolResult(success=True, output=data)

            elif action == "write":
                path.parent.mkdir(parents=True, exist_ok=True)
                self._atomic_write(path, str(content).encode("utf-8"))
                relative_path = path.relative_to(self.root_path).as_posix()
                return ToolResult(
                    success=True,
                    output=f"Successfully wrote {len(str(content))} bytes to '{relative_path}'",
                )

            elif action == "list":
                if not path.is_dir():
                    return ToolResult(
                        success=False, output="", error=f"Directory '{raw_path}' does not exist"
                    )
                entries = sorted(entry.name for entry in path.iterdir())
                return ToolResult(success=True, output="\n".join(entries))

            return ToolResult(success=False, output="", error=f"Unknown action '{action}'")

        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))

    def _resolve_path(self, value: Any) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError("A non-empty path is required")
        requested = Path(value).expanduser()
        target = (
            requested.resolve(strict=False)
            if requested.is_absolute()
            else (self.root_path / requested).resolve(strict=False)
        )
        try:
            relative = target.relative_to(self.root_path)
        except ValueError as exc:
            raise RuntimeError(f"Path '{value}' escapes the workspace root") from exc
        if relative.parts and relative.parts[0] in {".git", ".anka"}:
            raise RuntimeError(f"Path '{value}' is protected")
        return target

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
