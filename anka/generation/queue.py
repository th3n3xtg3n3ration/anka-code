"""
V2 Project Generation Architecture - File Generation Queue (One File Per LLM Request)
"""

from __future__ import annotations

import re
from typing import Dict, Optional

from anka.gateway import AIGateway, GatewayRequest
from anka.generation.spec import ProjectSpecification

# Files are regenerated whole, so anything longer cannot be shown in full.
MAX_REWRITE_CHARS = 60_000


class SingleFileCodeGenerator:
    """Generates ONE file per LLM request with full spec and existing files context."""

    def __init__(self, gateway: AIGateway) -> None:
        self.gateway = gateway

    async def generate_single_file(
        self,
        user_prompt: str,
        spec: ProjectSpecification,
        target_file_info: Dict[str, str],
        existing_files: Dict[str, str],
        repository_files: Optional[Dict[str, str]] = None,
        previous_content: Optional[str] = None,
        validation_error: Optional[str] = None,
        current_content: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        """Query LLM to generate production code for a SINGLE file."""
        file_path = target_file_info.get("path", "file.txt")
        file_desc = target_file_info.get("description", "")

        context_files = dict(repository_files or {})
        context_files.update(existing_files)
        # The target itself is sent separately and in full; a clipped copy here
        # would invite the model to drop everything past the cut.
        context_files.pop(file_path, None)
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
        current_context = ""
        if current_content is not None:
            if len(current_content) > MAX_REWRITE_CHARS:
                raise RuntimeError(
                    f"{file_path} is too large to rewrite safely "
                    f"({len(current_content)} of {MAX_REWRITE_CHARS} characters)"
                )
            current_context = (
                f"\nCurrent content of '{file_path}', which your output replaces entirely. "
                "Keep everything the task does not ask to change:\n"
                f"{current_content}\n"
            )
        retry_context = ""
        if previous_content is not None:
            retry_context = (
                f"\nYour previous version of '{file_path}' is WRONG:\n"
                f"{previous_content[:MAX_REWRITE_CHARS]}\n\n"
                f"This is how it failed:\n{validation_error or 'Unknown validation error'}\n\n"
                "Compare the expected and actual values above, find the line that causes the "
                "difference, and correct it. Return the file unchanged only if the fault is in another file.\n"
            )

        prompt = (
            f"You are an expert principal engineer working on project '{spec.project_name}' ({spec.project_type}).\n"
            f"Original User Goal: '{user_prompt}'\n"
            f"Tech Stack: Frontend={spec.frontend_stack}, Backend={spec.backend_stack}.\n"
            f"Relevant Existing and Generated Files:\n{existing_context}\n"
            f"{current_context}{retry_context}\n"
            f"TASK: Write the complete content of file: '{file_path}' ({file_desc}).\n"
            "Rules:\n"
            "1. Output ONLY the raw source code for this file.\n"
            "2. Do NOT write markdown commentary, explanations, or backtick wrappers if possible.\n"
            "3. No placeholders or TODOs. Write complete, working code, as short as the goal allows.\n"
            "4. Use only the standard library and what the project already depends on, unless "
            "the goal names another package. The code must run as it is, without installing "
            "anything.\n"
            "5. A runnable script prints something useful when started without arguments."
        )

        existing_chars = max(len(current_content or ""), len(previous_content or ""))
        req = GatewayRequest(
            prompt=prompt,
            # Roughly three characters per token, plus room for the change itself.
            max_tokens=max(8192, existing_chars // 3 + 4096),
            temperature=temperature,
            timeout_seconds=600.0,
        )

        resp = await self.gateway.execute_request(req)
        if resp.finish_reason.lower() in {"length", "max_tokens"}:
            raise RuntimeError(f"Model output for {file_path} was cut off before the end")
        code = re.sub(r"\A\s*<think>.*?</think>", "", resp.text, flags=re.DOTALL).strip()

        if code.startswith("```"):
            lines = code.splitlines()[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            code = "\n".join(lines).strip()

        if not code and not file_path.endswith("__init__.py"):
            raise RuntimeError(f"Model returned empty content for {file_path}")
        return f"{code}\n" if code else ""
