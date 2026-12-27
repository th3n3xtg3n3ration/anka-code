# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tips: one quiet line now and then for a command the user has not typed yet.

Off until the user turns them on, with `tips: true` in the settings or a plain sentence such as
"tips on". At most one a day, each tip at most three times, and never for a command already
typed or in a private conversation. The state is one small file in the user's own data folder.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from rich.text import Text

from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.workspace import config_root

KEY = "tips"
MAX_SHOWN = 3
MAX_USED = 300
FILE = "tips.json"
# The tip is written in English; the command must exist. tests/unit/test_tips.py checks both.
CATALOG = (
    ("/find", "/find WORDS searches this conversation, its answers and the output of commands."),
    ("/away", "/away shows on one page what finished, what was decided and what waits for you."),
    ("/when", "/when file NAME wakes Anka when that file changes, and uses no model for it."),
    ("/map", "/map shows the project as bars and a table."),
    ("/guide", "/guide lists the changed files in reading order."),
    ("/theme", "/theme changes the colors of the console."),
    ("/programs", "/programs shows what still runs in the background."),
    ("/parts", "/parts GOAL splits a big goal into parts that run side by side."),
)
# Plain sentences, matched whole and in lower case: anything else is a request as before.
ON = ("show tips", "tips on", "turn tips on", "ipuçlarını aç", "ipuçlarını göster", "ipuçları aç")
OFF = ("tips off", "turn tips off", "hide tips", "ipuçlarını kapat", "ipuçları kapat")


def _key(words: str) -> str:
    """Lower case with the Turkish i's folded together: "İPUÇLARI" and "ipuçları" are one key."""
    folded = words.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    return " ".join(folded.split()).strip(" .!")


def sentence(text: str) -> Optional[bool]:
    """True or False when the whole line is a sentence about tips; None for anything else."""
    words = _key(text)
    if words in {_key(item) for item in ON}:
        return True
    if words in {_key(item) for item in OFF}:
        return False
    return None


def _path() -> Path:
    return config_root() / FILE


def _load() -> Dict[str, Any]:
    """The saved state; an empty one when the file is missing or cannot be read."""
    try:
        raw = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _save(state: Dict[str, Any]) -> bool:
    """Write the state through a temporary file, so a cut-off write never leaves half a file."""
    path = _path()
    temp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        return False
    return True


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def note_used(command: str) -> None:
    """Remember that the user typed this command, so its tip is not shown again."""
    state = _load()
    used = [name for name in state.get("used", []) if isinstance(name, str)]
    if command in used:
        return
    state["used"] = (used + [command])[-MAX_USED:]
    _save(state)


def pick(state: Dict[str, Any]) -> Optional[tuple]:
    """The first tip for a command not typed yet and not shown too often; None when there is none."""
    used = set(state.get("used", []))
    shown = state.get("shown", {}) if isinstance(state.get("shown"), dict) else {}
    for command, text in CATALOG:
        if command in used or int(shown.get(command, 0) or 0) >= MAX_SHOWN:
            continue
        return command, text
    return None


def suggest(shell: Any, report: Any) -> None:
    """One quiet line after a finished request: at most one a day, and only when turned on."""
    if report.status != "done" or not shell.cfg.tips or shell.agent.private is not None:
        return
    state = _load()
    today = _today()
    if state.get("day") == today:
        return
    found = pick(state)
    if found is None:
        return
    command, text = found
    shown = dict(state.get("shown", {})) if isinstance(state.get("shown"), dict) else {}
    shown[command] = int(shown.get(command, 0) or 0) + 1
    # Marked before the line is shown: without the mark it would come after every request.
    if not _save({**state, "day": today, "shown": shown}):
        return
    shell.console.print(Text(t("Tip: {tip}", tip=t(text)), LOOK.muted))


def set_on(shell: Any, value: bool) -> None:
    """Turn tips on or off in the user's own settings, the way the look is saved."""
    path = shell.config_mgr.global_config_path
    text = "true" if value else "false"
    _change, _before, after = file_settings.plan(path, KEY, text)
    file_settings.write_text(path, after)
    shell.cfg.tips = value
    shell.console.print(
        Text(t("Tips are on. One a day at most." if value else "Tips are off."), LOOK.muted)
    )
