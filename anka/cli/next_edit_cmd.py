# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka next-edit`: one request as JSON on stdin, one suggestion as JSON on stdout."""

from __future__ import annotations

import json
import sys

import typer

from anka.agent.next_edit import clean, suggest

# What the editor may send at most: the code around the cursor and a few edits, nothing more.
MAX_REQUEST_BYTES = 64 * 1024


def add_next_edit_command(app: typer.Typer) -> None:
    @app.command("next-edit")
    def next_edit_cmd() -> None:
        """Read one request from stdin and print one suggestion; nothing is kept."""
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            _print("", "the request is too large")
            return
        try:
            data = clean(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            _print("", "the request is not JSON")
            return
        text, reason = suggest(data)
        _print(text, reason)


def _print(text: str, reason: str) -> None:
    sys.stdout.write(json.dumps({"text": text, "reason": reason}, ensure_ascii=True) + "\n")
    sys.stdout.flush()
