# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What stands at the right of the line under the input box: ``status_line:`` in the user's
settings, and /statusline, which picks it. With no setting the line stays as it is. The left side
is not a choice: it says the mode, a private conversation, and what a key would do now.
"""

from __future__ import annotations

import json
from typing import Any, List, NamedTuple, Optional

from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

FIELDS = ("model", "branch", "cost", "context")
DEFAULT = ["model"]
NAMES = {
    "model": "Model",
    "branch": "Git branch",
    "cost": "Cost of this session",
    "context": "Context in use",
}
BAD_SHAPE = "status_line must be a list of fields, such as [model, cost]. The default line stays."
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
    shown = {
        "model": state.model_name or "-",
        "branch": state.git_branch or "-",
        "cost": f"${state.cost_usd:.2f}",
        "context": t("{share} context", share=f"{state.context:.0%}"),
    }
    return [shown[name] for name in fields]


async def command(shell: Any, argument: str) -> None:
    """/statusline: pick the fields by a menu; the line changes only after a yes."""
    if argument.strip():
        raise RuntimeError(t("/statusline takes no words; pick the fields from the menu"))
    state = shell.screen.state
    current = shell.screen.status_fields
    chosen: List[str] = list(DEFAULT if current is None else current)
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
    if chosen == (DEFAULT if current is None else current):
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
    shell.screen.status_fields = chosen
