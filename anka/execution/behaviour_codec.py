# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Values of the behaviour check as JSON: what a run records, replays and compares.

Only the standard library, because the sandbox gets a copy of this file as well.
"""

from __future__ import annotations

import base64
import dataclasses
import datetime
import importlib
from typing import Any, Callable, Optional

MAX_ITEMS = 50
MAX_TEXT = 1_000
MAX_DEPTH = 6
SHOWN_CHARS = 160


class NotPlain(Exception):
    """A value that is not plain data."""


def plain(value: Any, depth: int = 0) -> bool:
    """Whether a value is None, a bool, a number, text, bytes, a date, a dataclass or a container of these."""
    if depth > MAX_DEPTH:
        return False
    if value is None or isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        return len(value) <= MAX_TEXT
    if isinstance(value, bytes):
        return len(value) <= MAX_TEXT
    if isinstance(value, (datetime.date, datetime.datetime)):
        return True
    if isinstance(value, (list, tuple, set)):
        return len(value) <= MAX_ITEMS and all(plain(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return len(value) <= MAX_ITEMS and all(
            plain(key, depth + 1) and plain(item, depth + 1) for key, item in value.items()
        )
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return all(
            plain(getattr(value, item.name), depth + 1) for item in dataclasses.fields(value)
        )
    return False


def encode(value: Any, depth: int = 0) -> Any:
    """Return JSON for a value; other objects become their type's name, never their contents."""
    if depth > MAX_DEPTH:
        return {"t": "deep"}
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return {"t": "float", "v": repr(value)}
    if isinstance(value, bytes):
        return {"t": "bytes", "v": base64.b64encode(value[:MAX_TEXT]).decode("ascii")}
    if isinstance(value, datetime.datetime):
        return {"t": "datetime", "v": value.isoformat()}
    if isinstance(value, datetime.date):
        return {"t": "date", "v": value.isoformat()}
    if isinstance(value, (list, tuple, set)):
        items = [encode(item, depth + 1) for item in list(value)[:MAX_ITEMS]]
        if isinstance(value, set):
            # Hash seeds differ between runs; the order must not.
            items.sort(key=repr)
        kind = "list" if isinstance(value, list) else "tuple" if isinstance(value, tuple) else "set"
        return {"t": kind, "v": items, "n": len(value)}
    if isinstance(value, dict):
        pairs = [
            [encode(k, depth + 1), encode(v, depth + 1)] for k, v in list(value.items())[:MAX_ITEMS]
        ]
        return {"t": "dict", "v": pairs, "n": len(value)}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = {
            item.name: encode(getattr(value, item.name), depth + 1)
            for item in dataclasses.fields(value)
        }
        return {
            "t": "dc",
            "mod": type(value).__module__,
            "cls": type(value).__qualname__,
            "f": fields,
        }
    return {"t": "object", "v": type(value).__qualname__}


def decode(data: Any, lookup: Optional[Callable[[str, str], Any]] = None) -> Any:
    """Return the value of encode(); a dataclass needs ``lookup(module, qualname)``."""
    if not isinstance(data, dict):
        return data
    kind = data.get("t")
    if kind == "float":
        return float(data["v"])
    if kind == "bytes":
        return base64.b64decode(data["v"])
    if kind == "datetime":
        return datetime.datetime.fromisoformat(data["v"])
    if kind == "date":
        return datetime.date.fromisoformat(data["v"])
    if kind in ("list", "tuple", "set"):
        items = [decode(item, lookup) for item in data["v"]]
        return {"list": list, "tuple": tuple, "set": set}[kind](items)
    if kind == "dict":
        return {decode(k, lookup): decode(v, lookup) for k, v in data["v"]}
    if kind == "dc" and lookup is not None:
        cls = lookup(data["mod"], data["cls"])
        fields = {name: decode(value, lookup) for name, value in data["f"].items()}
        return cls(
            **{item.name: fields[item.name] for item in dataclasses.fields(cls) if item.init}
        )
    raise NotPlain(f"cannot decode {kind}")


def import_qualname(module: str, qualname: str) -> Any:
    """Return the class or function a qualified name points to in an imported module."""
    value: Any = importlib.import_module(module)
    for part in qualname.split("."):
        value = getattr(value, part)
    return value


def show(data: Any, limit: int = SHOWN_CHARS) -> str:
    """Write a value as a short Python-like text for a person or the model."""
    text = _show(data)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _show(data: Any) -> str:
    if not isinstance(data, dict):
        return repr(data)
    kind = data.get("t")
    if kind == "float":
        return data["v"]
    if kind == "bytes":
        return f"b'{data['v']}'"
    if kind in ("date", "datetime"):
        return data["v"]
    if kind in ("list", "tuple", "set"):
        inner = ", ".join(_show(item) for item in data["v"])
        if kind == "list":
            return f"[{inner}]"
        if kind == "tuple":
            return f"({inner},)" if len(data["v"]) == 1 else f"({inner})"
        return f"{{{inner}}}" if data["v"] else "set()"
    if kind == "dict":
        return "{" + ", ".join(f"{_show(k)}: {_show(v)}" for k, v in data["v"]) + "}"
    if kind == "dc":
        return f"{data['cls']}(" + ", ".join(f"{k}={_show(v)}" for k, v in data["f"].items()) + ")"
    if kind == "object":
        return f"<{data['v']}>"
    return "..."
