# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The small window of `anka desktop --ask`: one text box, and what is typed starts a request.

The request goes to the last project used, which the window shows by name. It is queued like any
other request: the usual approvals of the project still apply, so nothing runs that the user did
not allow. Only the text the user types is the user's words.
"""

from __future__ import annotations

import html
import sqlite3
from pathlib import Path
from typing import Optional

from anka.cli.language import t
from anka.workspace import config_root

MAX_TEXT = 4000
BUDGET = 1.0
APPROVAL = "Safe"


def last_project() -> Optional[Path]:
    """The folder of the newest task, read only; None when Anka has no task yet."""
    db = config_root() / "tasks.db"
    if not db.exists():
        return None
    try:
        with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True) as conn:
            row = conn.execute("SELECT workspace FROM tasks ORDER BY rowid DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    if not row or not row[0]:
        return None
    folder = Path(row[0])
    return folder if folder.is_dir() else None


def page(project: Path) -> str:
    """The window's page: the project's name, one text box, and Enter sends."""
    name = html.escape(project.name or str(project))
    box = html.escape(t("Ask anything in {project}", project=project.name or ""))
    send = html.escape(t("Send"))
    return f"""<!doctype html><meta charset="utf-8">
<style>body{{font:14px -apple-system,system-ui,sans-serif;margin:16px}}
input{{width:100%;box-sizing:border-box;font:inherit;padding:8px}}
.name{{color:#666;margin-bottom:8px}}</style>
<div class="name">{name}</div>
<input id="text" autofocus placeholder="{box}" maxlength="{MAX_TEXT}">
<button id="send" onclick="send()">{send}</button>
<script>
function send() {{
  const box = document.getElementById("text");
  const text = box.value.trim();
  if (!text) return;
  window.pywebview.api.send(text).then(() => window.close());
}}
document.getElementById("text").addEventListener("keydown", e => {{ if (e.key === "Enter") send(); }});
</script>"""


def queue(text: str, project: Path) -> str:
    """Queue what the user typed in the project; returns the task id."""
    from anka.kernel.store import TaskStore

    words = " ".join(text.split())
    if not words or len(words) > MAX_TEXT:
        raise ValueError(t("Type a request of up to {max} characters", max=MAX_TEXT))
    record = TaskStore().submit(project, words, BUDGET, approval_mode=APPROVAL)
    return record.id


class AskApi:
    """What the window may call: one door, send. It reads nothing else."""

    def __init__(self, project: Path) -> None:
        self.project = project

    def send(self, text: str) -> str:
        return queue(str(text), self.project)


def run(folder: Optional[Path] = None) -> None:
    """Open the window and serve it until it closes."""
    from anka.desktop import DesktopError

    try:
        import webview
    except ImportError as exc:
        raise DesktopError(
            t("Anka Desktop needs pywebview. Install it with: pip install pywebview")
        ) from exc
    project = folder or last_project()
    if project is None:
        raise DesktopError(t("Open a project first, with: anka desktop PROJECT"))
    webview.create_window(
        "Anka", html=page(project), js_api=AskApi(project), width=480, height=150, resizable=False
    )
    webview.start()
