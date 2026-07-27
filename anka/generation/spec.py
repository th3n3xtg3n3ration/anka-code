"""
V2 Project Generation Architecture - Specifications, Intent Analysis & File Tree Generation
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List

from anka.gateway import AIGateway, GatewayRequest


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
        self.last_cost_usd = 0.0

    async def analyze(
        self,
        user_prompt: str,
        repository_context: str = "",
    ) -> ProjectSpecification:
        """Query LLM to extract project specification metadata."""
        prompt = (
            f"You are the Chief AI Systems Architect. Analyze the user prompt: '{user_prompt}'.\n"
            f"Current Repository Context:\n{repository_context or 'No existing repository context.'}\n"
            "Determine the ideal project name, type, and technology stack.\n"
            "Respond ONLY with a valid JSON object matching this schema:\n"
            "{\n"
            '  "project_name": "clean_snake_case_name",\n'
            '  "project_type": "Web App / Game / Backend API / CLI Tool / Microservice",\n'
            '  "frontend_stack": "HTML5 Canvas / React / Vue / Vanilla JS / None",\n'
            '  "backend_stack": "Python FastAPI / Node.js / Go / None",\n'
            '  "database_stack": "PostgreSQL / SQLite / None",\n'
            '  "realtime_stack": "WebSocket / SSE / None",\n'
            '  "change_mode": "modify or create"\n'
            "}\n"
            "Use project_name='.' when the request modifies the current repository.\n"
            "Do NOT include extra text or markdown formatting outside the JSON."
        )

        req = GatewayRequest(prompt=prompt, max_tokens=1024, temperature=0.1)

        resp = await self.gateway.execute_request(req)
        self.last_cost_usd = resp.cost_usd
        raw = _strip_json_fence(resp.text)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Intent analyzer returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RuntimeError("Intent analyzer response must be a JSON object")

        project_name = str(data.get("project_name") or "").strip()
        change_mode = str(data.get("change_mode") or "create").strip().lower()
        if change_mode not in {"modify", "create"}:
            raise RuntimeError("Intent analyzer returned an invalid change_mode")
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
        )


class FileTreeGenerator:
    """Generates file tree metadata ONLY (no source code generation at this stage)."""

    def __init__(self, gateway: AIGateway) -> None:
        self.gateway = gateway
        self.last_cost_usd = 0.0

    async def generate_file_tree(
        self,
        user_prompt: str,
        spec: ProjectSpecification,
        repository_context: str = "",
    ) -> List[Dict[str, str]]:
        """Generate file paths and metadata descriptions."""
        prompt = (
            f"You are the Architecture Planner. Design a modular file tree for project '{spec.project_name}' ({spec.project_type}).\n"
            f"User Prompt: '{user_prompt}'\n"
            f"Tech Stack: Frontend={spec.frontend_stack}, Backend={spec.backend_stack}.\n"
            f"Change Mode: {spec.change_mode}.\n"
            f"Current Repository Context:\n{repository_context or 'No existing repository context.'}\n"
            "List only the 1-5 files that must be created or fully rewritten.\n"
            "Prefer existing repository paths for modification tasks.\n"
            "Respond ONLY with a valid JSON array matching this schema:\n"
            "[\n"
            '  {"path": "folder_name/index.html", "description": "Frontend UI layout"},\n'
            '  {"path": "folder_name/server.py", "description": "Web server"}\n'
            "]\n"
            "Do NOT generate source code. Do NOT include markdown text outside JSON."
        )

        req = GatewayRequest(prompt=prompt, max_tokens=1024, temperature=0.1)

        resp = await self.gateway.execute_request(req)
        self.last_cost_usd = resp.cost_usd
        raw = _strip_json_fence(resp.text)
        try:
            data = json.loads(raw)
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
        return files


def _strip_json_fence(value: str) -> str:
    raw = value.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    return raw
