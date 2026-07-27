"""
V2 Project Generation Architecture - File Generation Queue (One File Per LLM Request)
"""

from __future__ import annotations

from typing import Dict, Optional

from anka.gateway import AIGateway, GatewayRequest
from anka.generation.spec import ProjectSpecification


class SingleFileCodeGenerator:
    """Generates ONE file per LLM request with full spec and existing files context."""

    def __init__(self, gateway: AIGateway) -> None:
        self.gateway = gateway
        self.last_cost_usd = 0.0

    async def generate_single_file(
        self,
        user_prompt: str,
        spec: ProjectSpecification,
        target_file_info: Dict[str, str],
        existing_files: Dict[str, str],
        repository_files: Optional[Dict[str, str]] = None,
        previous_content: Optional[str] = None,
        validation_error: Optional[str] = None,
    ) -> str:
        """Query LLM to generate production code for a SINGLE file."""
        file_path = target_file_info.get("path", "file.txt")
        file_desc = target_file_info.get("description", "")

        context_files = dict(repository_files or {})
        context_files.update(existing_files)
        context_parts = []
        context_chars = 0
        for path, content in context_files.items():
            snippet = content[:4_000]
            if context_chars + len(snippet) > 16_000:
                snippet = snippet[: max(0, 16_000 - context_chars)]
            if not snippet:
                break
            context_parts.append(f"\n--- {path} ---\n{snippet}")
            context_chars += len(snippet)
            if context_chars >= 16_000:
                break
        existing_context = "".join(context_parts) or "None"
        retry_context = ""
        if previous_content is not None:
            retry_context = (
                "\nA previous generation failed validation.\n"
                f"Validation error: {validation_error or 'Unknown validation error'}\n"
                f"Previous content:\n{previous_content[:8_000]}\n"
                "Correct the validation error while preserving the intended behavior.\n"
            )

        prompt = (
            f"You are an expert principal engineer working on project '{spec.project_name}' ({spec.project_type}).\n"
            f"Original User Goal: '{user_prompt}'\n"
            f"Tech Stack: Frontend={spec.frontend_stack}, Backend={spec.backend_stack}.\n"
            f"Relevant Existing and Generated Files:\n{existing_context}\n"
            f"{retry_context}\n"
            f"TASK: Generate complete, production-ready, full source code for file: '{file_path}' ({file_desc}).\n"
            "Rules:\n"
            "1. Output ONLY the raw source code for this file.\n"
            "2. Do NOT write markdown commentary, explanations, or backtick wrappers if possible.\n"
            "3. No placeholders, no TODOs, no simulated code. Write complete, working code."
        )

        req = GatewayRequest(
            prompt=prompt, model_name="openrouter/auto", max_tokens=4096, temperature=0.2
        )

        resp = await self.gateway.execute_request(req)
        self.last_cost_usd = resp.cost_usd
        code = resp.text.strip()

        if code.startswith("```"):
            lines = code.splitlines()[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            code = "\n".join(lines).strip()

        if not code:
            raise RuntimeError(f"Model returned empty content for {file_path}")
        return code
