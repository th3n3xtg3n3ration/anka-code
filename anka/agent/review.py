# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
V2 Project Generation Architecture - File Code Reviewer & Syntax Validator
"""

from __future__ import annotations

import ast
import json
from typing import Tuple


class CodeReviewer:
    """Reviews generated code for AST syntax validity and basic sanity."""

    def review_file(self, file_path: str, content: str) -> bool:
        """Verify code syntax and return True if valid."""
        valid, _ = self.review_file_with_feedback(file_path, content)
        return valid

    def review_file_with_feedback(self, file_path: str, content: str) -> Tuple[bool, str]:
        """Verify generated content and return actionable validation feedback."""
        if not content.strip() and not file_path.endswith("__init__.py"):
            return False, "File content is empty"

        if file_path.endswith(".py"):
            try:
                ast.parse(content)
                return True, ""
            except SyntaxError as exc:
                return False, f"Python syntax error at line {exc.lineno}: {exc.msg}"

        if file_path.endswith(".html"):
            valid = any(tag in content.lower() for tag in ("<html", "<canvas", "<body", "<div"))
            return (True, "") if valid else (False, "HTML has no document or root element")

        if file_path.endswith(".json"):
            try:
                json.loads(content)
                return True, ""
            except json.JSONDecodeError as exc:
                return False, f"JSON syntax error at line {exc.lineno}: {exc.msg}"

        return True, ""
