# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The keys of the console that the user may change, and /keys which shows them.

Only the user's own settings count (``keys:`` in anka.yaml); a project cannot choose keys.
Esc and Ctrl+C always stop Anka and no action can take them. A key that cannot be used is
told once at start, and the default key stays.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable

# Action -> (default key, meaning). "stop" adds a key besides Esc; it has no default.
ACTIONS: Dict[str, Tuple[str, str]] = {
    "newline": ("c-j", "New line"),
    "search": ("c-r", "Search earlier requests"),
    "editor": ("c-g", "Write the request in your editor"),
    "details": ("c-o", "Show the last shortened output or diff in full"),
    "paste_image": ("c-v", "Attach the picture in the clipboard"),
    "draft": ("c-s", "Put the request aside; in the empty box, bring it back"),
    "clear": ("c-l", "Redraw the screen"),
    "stop": ("", "Stop the current work, besides Esc"),
}
# Keys that Anka uses for something else already; no action may take them. For a terminal
# Ctrl+M is Enter, Ctrl+I is Tab, and Ctrl+H is Backspace.
TAKEN = frozenset({"c-c", "c-d", "c-b", "c-t", "c-z", "c-m", "c-i", "c-h"})
_CTRL = re.compile(r"(?:ctrl\+|c-)([a-z])")

BAD_SHAPE = "keys must be a list of action and key, such as newline: ctrl+k. The default keys stay."
UNKNOWN = "Unknown key action {action}; the actions are {names}. It is left out."
NOT_A_KEY = "{key} is not a key Anka can use: only Ctrl with a letter. {action} keeps {default}."
TAKEN_KEY = "{key} is taken by Anka itself. {action} keeps {default}."
USED = "{key} is already used by {other}. {action} keeps {default}."
ALWAYS = "Esc and Ctrl+C always stop Anka."
NO_WORDS = "/keys shows the keys. Change them in the file of your settings, under keys:"


class Resolved(NamedTuple):
    """The keys that the user chose, and what was told about the others."""

    own: Dict[str, str]
    notes: List[str]


def parse(text: Any) -> Optional[str]:
    """The key name for "ctrl+k" or "c-k"; None for anything else."""
    if not isinstance(text, str):
        return None
    word = text.strip().lower().replace(" ", "")
    found = _CTRL.fullmatch(word)
    return f"c-{found.group(1)}" if found else None


def label(key: str) -> str:
    """How a key name is written for people."""
    return "Ctrl+" + key[2:].upper() if key.startswith("c-") else key


def key_for(own: Dict[str, str], action: str) -> str:
    """The key in force for an action: the user's, or the default."""
    return own.get(action) or ACTIONS[action][0]


def _default(action: str) -> str:
    return label(ACTIONS[action][0]) if ACTIONS[action][0] else "Esc"


def resolve(setting: Any) -> Resolved:
    """Check the user's ``keys:`` setting: each action gets its key, or keeps its default."""
    if not setting:
        return Resolved({}, [])
    if not isinstance(setting, dict):
        return Resolved({}, [t(BAD_SHAPE)])
    own: Dict[str, str] = {}
    notes: List[str] = []
    for action, text in setting.items():
        name = str(action)
        if name not in ACTIONS:
            notes.append(t(UNKNOWN, action=printable(name), names=", ".join(ACTIONS)))
            continue
        key = parse(text)
        if key is None or key in TAKEN:
            say, shown = (
                (NOT_A_KEY, printable(str(text))) if key is None else (TAKEN_KEY, label(key))
            )
            notes.append(t(say, key=shown, action=name, default=_default(name)))
            continue
        own[name] = key
    # Only now, so that two actions can swap their keys. An action that loses its new key goes
    # back to its default, which another one may have taken: look again until nothing changes.
    while True:
        clash = next(
            (
                (name, other)
                for name in reversed(list(own))
                for other in ACTIONS
                if other != name and key_for(own, other) == own[name]
            ),
            None,
        )
        if clash is None:
            break
        name, other = clash
        key = label(own.pop(name))
        notes.append(t(USED, key=key, other=other, action=name, default=_default(name)))
    return Resolved(own, notes)


def command(shell: Any, argument: str) -> None:
    """/keys: the keys in force, and whether each one is the user's or the default."""
    if argument.strip():
        raise RuntimeError(t(NO_WORDS))
    own = shell.screen.keys
    print_ = shell.console.print
    print_(Text(t("Keys of the console"), style=LOOK.warn))
    for action, (default, meaning) in ACTIONS.items():
        key = own.get(action)
        if action == "stop":
            shown = f"Esc, {label(key)}" if key else "Esc"
            source = t("your setting") if key else t("default")
        else:
            shown = label(key or default)
            source = t("your setting") if key else t("default")
        print_(f"  {shown:<16}{t(meaning):<60}{source}")
    print_(Text(f"  {t(ALWAYS)}"))
    for note in shell.key_notes:
        print_(Text(printable(note), style=LOOK.warn))
