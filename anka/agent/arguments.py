"""Fit what a model sent to what a tool takes.

Models mix up the names of similar tools of other agents, and send text where a tool
takes something else. Only what has one possible meaning is put right.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from anka.conversation.tools import ToolError

OTHER_NAMES = {
    "path": ("file_path", "filepath", "filename", "file"),
    "old_text": ("old_string", "old_str", "old"),
    "new_text": ("new_string", "new_str", "new"),
    "content": ("contents", "file_text", "text"),
    "command": ("cmd",),
    "pattern": ("query", "regex"),
    "list_files.pattern": ("path", "folder", "directory"),
    "files": ("glob", "include", "path"),
    "start": ("start_line", "offset"),
    "end": ("end_line",),
    "replace_all": ("replaceAll",),
}
# They only explain a call, or say what holds anyway.
WITHOUT_EFFECT = {"description", "explanation", "reason"}
FOLDERS = {"cwd", "workdir", "working_directory", "directory"}


def fitted(args: Dict[str, Any], spec: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Return the arguments as the tool expects them, and the names it does not know."""
    known, required = spec["parameters"]["properties"], spec["parameters"].get("required", [])
    result = {name: value for name, value in args.items() if value is not None}
    for name in known:
        names = OTHER_NAMES.get(f"{spec['name']}.{name}") or OTHER_NAMES.get(name, ())
        others = [other for other in names if other in result]
        if name not in result and len(others) == 1 and others[0] not in known:
            result[name] = result.pop(others[0])
    first, limit = str(result.get("start") or 1), str(result.get("limit"))
    if "end" in known and "end" not in result and first.isdecimal() and limit.isdecimal():
        result["end"] = max(1, int(first)) + int(limit) - 1
        del result["limit"]
    missing = [name for name in required if name not in result]
    if missing:
        sent = f"; got {', '.join(args)}" if args else ""
        raise ToolError(f"missing argument {', '.join(missing)}{sent}")
    for name in known:
        if name in result:
            result[name] = _typed(name, result[name], known[name].get("type"), result)
    unknown = [name for name in result if name not in known and name not in WITHOUT_EFFECT]
    folder = next((name for name in unknown if name in FOLDERS), None)
    if folder and "command" in known:  # It would run in the wrong place.
        raise ToolError(f"there is no argument {folder}; begin the command with cd instead")
    return result, unknown


def _typed(name: str, value: Any, kind: Any, args: Dict[str, Any]) -> Any:
    if kind == "string" and isinstance(value, (dict, list)):
        # The content of a JSON file, not yet written as text.
        if name == "content" and str(args.get("path", "")).endswith(".json"):
            return json.dumps(value, indent=2, ensure_ascii=False)
        raise ToolError(f"{name} must be a string")
    if kind == "boolean" and not isinstance(value, bool):
        # bool("false") is True.
        said = {"true": True, "false": False}.get(str(value).strip().lower())
        if said is None:
            raise ToolError(f"{name} must be true or false")
        return said
    if kind == "array" and isinstance(value, str) and value.lstrip().startswith("["):
        try:
            return json.loads(value, strict=False)
        except json.JSONDecodeError:
            return value
    return value
