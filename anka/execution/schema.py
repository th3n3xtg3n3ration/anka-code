# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Check a JSON value against the common part of JSON Schema."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

TYPES = {
    "string": str,
    "number": (int, float),
    "integer": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
    "null": type(None),
}
# Keywords that say something without limiting anything.
NOTES = {"$schema", "$id", "$comment", "title", "description", "default", "examples"}
LIMITS = {
    "minimum": lambda value, limit: value >= limit,
    "maximum": lambda value, limit: value <= limit,
    "minLength": lambda value, limit: len(value) >= limit,
    "maxLength": lambda value, limit: len(value) <= limit,
    "minItems": lambda value, limit: len(value) >= limit,
    "maxItems": lambda value, limit: len(value) <= limit,
}
LIMITED = {"minimum": "number", "maximum": "number", "minLength": "string", "maxLength": "string"}
CHECKED = {"type", "properties", "required", "items", "enum", "const", "additionalProperties"}
MAX_DEPTH = 40
MAX_PROBLEMS = 8
FENCE = re.compile(r"\A\s*```\w*\s*\n(.*?)\n?\s*```\s*\Z", re.DOTALL)


def _is(value: Any, name: str) -> bool:
    if isinstance(value, bool):  # In Python a truth value is a number too.
        return name == "boolean"
    if name == "integer":
        if isinstance(value, int):  # Python integers have no size limit; floats do.
            return True
        return isinstance(value, float) and value.is_integer()
    return isinstance(value, TYPES[name])


def _names(schema: Dict[str, Any]) -> List[str]:
    wanted = schema.get("type")
    return [wanted] if isinstance(wanted, str) else list(wanted or [])


def not_checkable(schema: Any, where: str = "$", depth: int = 0) -> List[str]:
    """Say what in a schema this module cannot check; a match must never be claimed for it."""
    if not isinstance(schema, dict):
        return [f"{where}: a schema must be an object"]
    if depth > MAX_DEPTH:
        return [f"{where}: nested too deeply"]
    found = [
        f"{where}: {key} is not supported"
        for key in schema
        if key not in CHECKED and key not in NOTES and key not in LIMITS
    ]
    names = schema.get("type", [])
    names = [names] if isinstance(names, str) else names
    if not isinstance(names, list) or any(
        not isinstance(name, str) or name not in TYPES for name in names
    ):
        found.append(f"{where}: type must name string, number, integer, boolean, object, array")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        found.append(f"{where}: properties must be an object")
        properties = {}
    for name, part in properties.items():
        found += not_checkable(part, f"{where}.{name}", depth + 1)
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        found.append(f"{where}: required must be a list of names")
    if "enum" in schema and not isinstance(schema["enum"], list):
        found.append(f"{where}: enum must be a list")
    if "items" in schema:
        found += not_checkable(schema["items"], f"{where}[]", depth + 1)
    more = schema.get("additionalProperties", True)
    if not isinstance(more, bool):
        found += not_checkable(more, f"{where}.*", depth + 1)
    for key in LIMITS:
        if key in schema and (
            isinstance(schema[key], bool) or not isinstance(schema[key], (int, float))
        ):
            found.append(f"{where}: {key} must be a number")
    return found


def mismatches(value: Any, schema: Dict[str, Any], where: str = "$") -> List[str]:
    """Say where a value does not match a schema that ``not_checkable`` accepted."""
    names = _names(schema)
    if names and not any(_is(value, name) for name in names):
        return [f"{where}: expected {' or '.join(names)}, got {_kind(value)}"]
    found: List[str] = []
    if "enum" in schema and not any(_same(value, item) for item in schema["enum"]):
        found.append(f"{where}: must be one of {json.dumps(schema['enum'], ensure_ascii=False)}")
    if "const" in schema and not _same(value, schema["const"]):
        found.append(f"{where}: must be {json.dumps(schema['const'], ensure_ascii=False)}")
    for key, holds in LIMITS.items():
        fits = _is(value, LIMITED.get(key, "array"))
        if key in schema and fits and not holds(value, schema[key]):
            found.append(f"{where}: {key} is {schema[key]}")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        found += [
            f"{where}: {name} is missing"
            for name in schema.get("required", [])
            if name not in value
        ]
        more = schema.get("additionalProperties", True)
        for name, part in value.items():
            if name in properties:
                found += mismatches(part, properties[name], f"{where}.{name}")
            elif more is False:
                found.append(f"{where}: {name} is not allowed")
            elif isinstance(more, dict):
                found += mismatches(part, more, f"{where}.{name}")
    if isinstance(value, list) and "items" in schema:
        for index, part in enumerate(value):
            found += mismatches(part, schema["items"], f"{where}[{index}]")
    return found[:MAX_PROBLEMS]


def _same(value: Any, other: Any) -> bool:
    """Equal as JSON, inside lists and objects too: true is not 1."""
    if isinstance(value, bool) or isinstance(other, bool):
        return value is other
    if isinstance(value, (int, float)) and isinstance(other, (int, float)):
        return value == other
    if isinstance(value, list) and isinstance(other, list):
        return len(value) == len(other) and all(_same(a, b) for a, b in zip(value, other))
    if isinstance(value, dict) and isinstance(other, dict):
        return value.keys() == other.keys() and all(_same(value[k], other[k]) for k in value)
    return type(value) is type(other) and value == other


def _kind(value: Any) -> str:
    return next(
        name
        for name in ("boolean", "null", "string", "array", "object", "number")
        if _is(value, name)
    )


def read_reply(text: str) -> Any:
    """Parse what a model sent as JSON, with or without a code fence around it."""
    fenced = FENCE.match(text)
    return json.loads(fenced.group(1) if fenced else text, parse_constant=_no_number)


def _no_number(name: str) -> Any:
    """NaN and Infinity are no JSON, and a reader of the result would stumble over them."""
    raise ValueError(f"{name} is not a JSON value")
