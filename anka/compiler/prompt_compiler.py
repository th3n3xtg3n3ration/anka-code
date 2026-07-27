"""
Anka Compiler Subsystem - DSPy Prompt Optimizer
"""

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("anka.compiler.prompt_compiler")


class PromptCompiler:
    """Compiles and optimizes prompt templates with few-shot example selection."""

    def __init__(self) -> None:
        self._compiled_templates: Dict[str, str] = {}

    def compile_template(
        self,
        template_name: str,
        base_prompt: str,
        few_shot_examples: Optional[List[Dict[str, str]]] = None,
        constraints: Optional[List[str]] = None,
    ) -> str:
        compiled = base_prompt.strip()

        if constraints:
            compiled += "\n\nCONSTRAINTS:\n" + "\n".join(f"- {c}" for c in constraints)

        if few_shot_examples:
            compiled += "\n\nFEW-SHOT EXAMPLES:\n"
            for i, ex in enumerate(few_shot_examples, 1):
                compiled += f"Example {i}:\n  Input: {ex.get('input', '')}\n  Output: {ex.get('output', '')}\n"

        self._compiled_templates[template_name] = compiled
        logger.info("Compiled prompt template '%s'", template_name)
        return compiled

    def get_compiled(self, template_name: str) -> Optional[str]:
        return self._compiled_templates.get(template_name)
