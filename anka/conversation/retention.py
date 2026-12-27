# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Old conversations go after keep_conversations_days, but only with the user's word.

The first start after the setting was changed counts them and asks. A yes is kept in the state
folder, and later starts remove older ones without asking while it stands. A no removes nothing
and the question comes again after a week. Pinned conversations and the open one are never
removed, and nobody is asked where no one can answer.
"""

from __future__ import annotations

import json
import re
import time
from typing import Callable, List, Optional

from anka.conversation.session import SESSION_ID, SessionManager
from anka.workspace import config_root

STATE = "retention.json"
DAY_SECONDS = 86_400
QUIET_SECONDS = 7 * DAY_SECONDS  # After a no, the question waits this long.


def _state() -> dict:
    try:
        data = json.loads((config_root() / STATE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(days: int, allowed: bool, refused: float = 0.0) -> None:
    folder = config_root()
    folder.mkdir(parents=True, exist_ok=True)
    state = {"days": days, "allowed": allowed, "refused": refused}
    (folder / STATE).write_text(json.dumps(state), encoding="utf-8")


def stale(manager: SessionManager, days: int, now: Optional[float] = None) -> List[str]:
    """The conversations not used for ``days`` days, without the pinned and the open ones."""
    limit = (time.time() if now is None else now) - days * DAY_SECONDS
    kept = set(manager.pinned_ids())
    active = manager.active_session()
    if active is not None:
        kept.add(active.session_id)
    found = []
    for path in manager.storage_dir.glob("session-*.json"):
        name = path.stem
        if not re.fullmatch(SESSION_ID, name) or name in kept or manager.open_elsewhere(name):
            continue
        try:
            if path.stat().st_mtime < limit:
                found.append(name)
        except OSError:
            continue
    return sorted(found)


def keep_old(
    manager: SessionManager,
    days: int,
    ask: Optional[Callable[[int], bool]] = None,
) -> List[str]:
    """Remove old conversations as the setting says; return the names removed.

    ``ask`` gets the number of conversations that would go, and answers yes or no. A no removes
    nothing, and the question comes again at the next start. Without ``ask`` nothing is asked.
    """
    if days <= 0:
        if _state():
            _save(0, False)
        return []
    allowed = _state().get("days") == days and _state().get("allowed") is True
    if not allowed:
        found = stale(manager, days)
        if not found:
            _save(days, True)
            return []
        if ask is None or not ask(len(found)):
            return []
        _save(days, True)
    found = stale(manager, days)
    for name in found:
        manager.remove(name)
    return found


def at_console(t: Callable[..., str]) -> None:
    """Ask once in the terminal, before the console opens; nothing is asked without a terminal."""
    from anka.agent.trust import _at_terminal
    from anka.conversation.session import SessionManager as Manager

    days = _configured_days()
    if days <= 0 or not _at_terminal():
        return
    last = _state()
    if last.get("days") == days and time.time() - float(last.get("refused") or 0) < QUIET_SECONDS:
        return  # The user said no this week.

    def ask(count: int) -> bool:
        print(
            t(
                "Remove the conversations not used for {days} days, {count} in all, for good? "
                "Pinned ones and the open one stay.",
                count=count,
                days=days,
            )
        )
        print(f"  1. {t('Yes')}\n  2. {t('No, not for now')}")
        try:
            choice = input(f"{t('Choose 1 or 2')}: ").strip()
        except EOFError:
            choice = ""
        if choice != "1":
            _save(days, False, time.time())
        return choice == "1"

    keep_old(Manager(), days, ask)


def _configured_days() -> int:
    from anka.cli.config.manager import ConfigError, ConfigManager

    try:
        return int(ConfigManager().load_config().keep_conversations_days)
    except (ConfigError, OSError, ValueError):  # Told by the console itself; nothing is removed.
        return 0
