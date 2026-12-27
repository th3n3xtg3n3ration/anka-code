# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The fields of the line under the input box: ``status_line:`` in the user's settings, and
/statusline, which picks them. With no setting the line stays as it is.
"""

from __future__ import annotations

import json
from typing import Any, List, NamedTuple, Optional

from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

FIELDS = ("mode", "model", "branch", "cost", "context", "tests")
NAMES = {
    "mode": "Mode",
    "model": "Model",
    "branch": "Git branch",
    "cost": "Cost of this session",
    "context": "Context in use",
    "tests": "Last test run",
}
BAD_SHAPE = "status_line must be a list of fields, such as [mode, model]. The default line stays."
UNKNOWN = "Unknown status fields {names} are left out. The fields are: {fields}."
PICK = "Fields of the line under the box. Pick to show or hide, then Done."
KEEP = "Keep this line?"
NOTHING = "Nothing was changed."


class Parsed(NamedTuple):
    """The fields in force (None: the default line) and what was told about the setting."""

    fields: Optional[List[str]]
    notes: List[str]


def resolve(setting: Any) -> Parsed:
    """Keep the known fields in the user's order; say once what could not be used."""
    if setting is None:
        return Parsed(None, [])
    if not isinstance(setting, list):
        return Parsed(None, [t(BAD_SHAPE)])
    fields: List[str] = []
    unknown: List[str] = []
    for item in setting:
        name = str(item).strip().lower()
        if name in FIELDS:
            if name not in fields:
                fields.append(name)
        else:
            unknown.append(printable(str(item)))
    notes = []
    if unknown:
        notes.append(t(UNKNOWN, names=", ".join(unknown), fields=", ".join(FIELDS)))
    return Parsed(fields, notes)


def values(state: Any, fields: List[str]) -> List[str]:
    """What each field shows now, in the order given."""
    from anka.cli.ui.composer import MODES  # The composer imports this module.

    shown = {
        "mode": t(MODES.get(state.mode, state.mode)),
        "model": state.model_name or "-",
        "branch": state.git_branch or "-",
        "cost": f"${state.cost_usd:.2f}",
        "context": f"{state.context:.0%} context",
        # Not recorded by the console yet: /test does not tell the line.
        "tests": getattr(state, "tests", "") or "-",
    }
    return [shown[name] for name in fields]


def text(state: Any, fields: List[str]) -> str:
    """The line itself: the values joined by a dot."""
    return " · ".join(values(state, fields))


async def command(shell: Any, argument: str) -> None:
    """/statusline: pick the fields by a menu; the line changes only after a yes."""
    if argument.strip():
        raise RuntimeError(t("/statusline takes no words; pick the fields from the menu"))
    state = shell.screen.state
    current = shell.screen.status_fields
    chosen: List[str] = list(current or [])
    while True:
        options = []
        for name in FIELDS:
            mark = "[x]" if name in chosen else "[ ]"
            shown = values(state, [name])[0]
            options.append(Option(name, f"{mark} {t(NAMES[name])}: {shown}"))
        options.append(Option("done", t("Done")))
        pick = await shell.screen.choose_async(t(PICK), options)
        if pick is None:
            return
        if pick == "done":
            break
        if pick in chosen:
            chosen.remove(pick)
        else:
            chosen.append(pick)
    if chosen == list(current or []):
        raise RuntimeError(t(NOTHING))
    yes = await shell.screen.choose_async(
        t(KEEP), [Option("yes", t("Yes, keep it")), Option("no", t("No"))]
    )
    if yes != "yes":
        return
    path = shell.config_mgr.global_config_path
    try:
        _change, _before, after = file_settings.plan(path, "status_line", json.dumps(chosen))
        file_settings.write_text(path, after)
    except file_settings.SettingsError as error:
        raise RuntimeError(str(error)) from error
    shell._reload_settings("status_line")
    shell.screen.status_fields = chosen or []
