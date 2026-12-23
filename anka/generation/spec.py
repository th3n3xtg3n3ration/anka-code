"""
V2 Project Generation Architecture - Specifications, Intent Analysis & File Tree Generation
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from anka.gateway import AIGateway, GatewayRequest

MAX_PLANNED_FILES = 5

PLAN_PROMPT = """You plan which files a request creates or changes. Do not write source code.

Repository:
{repository}

Request: {request}

Match the size of the request:
- A simple script, example, or snippet is exactly ONE new file at the top level, such as
  "hello.py". No tests, README, or configuration unless the request mentions them. When
  the request names no topic, choose something tiny and general, not the project's topic.
- A change to existing code touches the fewest files possible, usually one or two. Copy
  existing paths exactly as listed above. Existing tests must keep passing unchanged.
- Only an application or project gets a directory of its own, with at most {limit} files
  under it, including a test file when it contains logic.

Reply ONLY with one JSON object:
{{
  "change_mode": "create" for new files or "modify" for existing ones,
  "project_name": "." or the new project's directory in snake_case,
  "project_type": "Script / Library / CLI Tool / Web App / Game / Backend API",
  "frontend_stack": "None",
  "backend_stack": "Python",
  "files": [{{"path": "relative/path.py", "description": "What it contains or what changes"}}]
}}"""


@dataclass
class ProjectSpecification:
    """Dataclass storing project architecture spec and metadata."""

    project_name: str
    project_type: str
    frontend_stack: str
    backend_stack: str
    database_stack: str
    realtime_stack: str
    change_mode: str = "create"
    target_files: List[Dict[str, str]] = field(
        default_factory=list
    )  # [{"path": "...", "description": "..."}]


class IntentAnalyzer:
    """Analyzes prompt to determine project type, architecture, and technology stack."""

    def __init__(self, gateway: AIGateway) -> None:
        self.gateway = gateway

    async def analyze(
        self,
        user_prompt: str,
        repository_context: str = "",
    ) -> ProjectSpecification:
        """Query LLM to extract project specification metadata."""
        prompt = PLAN_PROMPT.format(
            limit=MAX_PLANNED_FILES,
            repository=repository_context or "Empty.",
            request=user_prompt,
        )

        req = GatewayRequest(prompt=prompt, max_tokens=2048, temperature=0.1, timeout_seconds=180.0)

        resp = await self.gateway.execute_request(req)
        raw = resp.text
        try:
            data = _parse_json(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Intent analyzer returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RuntimeError("Intent analyzer response must be a JSON object")

        change_mode = str(data.get("change_mode") or "create").strip().lower()
        if change_mode not in {"modify", "create"}:
            raise RuntimeError("Intent analyzer returned an invalid change_mode")
        # Only new projects have a name of their own to put files under.
        project_name = (
            "." if change_mode == "modify" else str(data.get("project_name") or "").strip()
        )
        if not project_name:
            raise RuntimeError("Intent analyzer did not provide project_name")
        if project_name != "." and (
            project_name != re.sub(r"[^A-Za-z0-9_.-]", "_", project_name)
            or project_name in {"..", ""}
        ):
            raise RuntimeError("Intent analyzer returned an unsafe project_name")

        return ProjectSpecification(
            project_name=project_name,
            project_type=str(data.get("project_type") or "Unknown"),
            frontend_stack=str(data.get("frontend_stack") or "None"),
            backend_stack=str(data.get("backend_stack") or "None"),
            database_stack=str(data.get("database_stack") or "None"),
            realtime_stack=str(data.get("realtime_stack") or "None"),
            change_mode=change_mode,
            target_files=_planned_files(data.get("files")),
        )


class FileTreeGenerator:
    """Generates file tree metadata ONLY (no source code generation at this stage)."""

    def __init__(self, gateway: AIGateway) -> None:
        self.gateway = gateway

    async def generate_file_tree(
        self,
        user_prompt: str,
        spec: ProjectSpecification,
        repository_context: str = "",
    ) -> List[Dict[str, str]]:
        """Generate file paths and metadata descriptions."""
        if spec.change_mode == "modify":
            rules = (
                "This changes an EXISTING repository. Choose the fewest files that complete the "
                "request, usually one or two.\n"
                "Copy existing paths exactly as listed above; do not add directories to them.\n"
                "Do not list documentation, configuration, or existing test files unless the "
                "request asks to change them. Existing tests must keep passing unchanged.\n"
            )
            example = '[{"path": "existing_file.py", "description": "What changes here"}]'
        else:
            rules = (
                f"This creates the NEW project '{spec.project_name}' ({spec.project_type}, "
                f"frontend: {spec.frontend_stack}, backend: {spec.backend_stack}).\n"
                f"Put its 1-{MAX_PLANNED_FILES} files under '{spec.project_name}/', including a "
                "test file when it contains logic.\n"
            )
            example = f'[{{"path": "{spec.project_name}/main.py", "description": "Entry point"}}]'
        prompt = (
            "You plan which files a code change touches.\n"
            f"Repository:\n{repository_context or 'Empty.'}\n\n"
            f"Request: {user_prompt}\n\n"
            f"{rules}"
            f"Reply ONLY with a JSON array of at most {MAX_PLANNED_FILES} files, for example:\n"
            f"{example}\n"
            "Do not write source code."
        )

        req = GatewayRequest(prompt=prompt, max_tokens=2048, temperature=0.1, timeout_seconds=180.0)

        resp = await self.gateway.execute_request(req)
        raw = resp.text
        try:
            data = _parse_json(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("File tree generator returned invalid JSON") from exc
        if not isinstance(data, list) or not data:
            raise RuntimeError("File tree generator returned no files")

        files: List[Dict[str, str]] = []
        for item in data:
            if not isinstance(item, dict):
                raise RuntimeError("File tree entries must be JSON objects")
            path = str(item.get("path") or "").strip()
            if not path:
                raise RuntimeError("File tree entry is missing a path")
            files.append(
                {
                    "path": path,
                    "description": str(item.get("description") or "Generated module"),
                }
            )
        return files[:MAX_PLANNED_FILES]


def _planned_files(value: Any) -> List[Dict[str, str]]:
    """Read the file list of a plan; anything unusable means it must be asked for."""
    if not isinstance(value, list):
        return []
    files: List[Dict[str, str]] = []
    for item in value[:MAX_PLANNED_FILES]:
        path = str(item.get("path") or "").strip() if isinstance(item, dict) else ""
        if not path:
            return []
        files.append({"path": path, "description": str(item.get("description") or "")})
    return files


def _parse_json(value: str) -> Any:
    """Decode the first JSON document in a reply, ignoring reasoning, fences, and prose."""
    text = re.sub(r"<think>.*?</think>", "", value, flags=re.DOTALL)
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[{\[]", text):
        try:
            document, _end = decoder.raw_decode(text[match.start() :])
        except json.JSONDecodeError:
            continue
        return document
    raise json.JSONDecodeError("No JSON document found", text, 0)
