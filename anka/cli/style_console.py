# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/style in the console: the reply style in force, or a new one. Kept as the user's setting."""

from __future__ import annotations

import json
from typing import Any

from rich.text import Text

from anka.agent import styles
from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable

NOW = "Reply style: {style}"
PROBLEMS = {
    "name": "A style name is letters, digits and dashes: {name}",
    "missing": "No style {name}: put its text in styles/{name}.md in your Anka folder, at most 2000 characters",
    "long": "The style {name} is longer than 2000 characters",
    "empty": "The style {name} is empty",
}


async def command(shell: Any, argument: str) -> None:
    """Show the style, set one by name, or turn it off."""
    name = argument.strip().lower()
    if not name:
        current = shell.cfg.style or "off"
        shell.console.print(Text(t(NOW, style=current), style=LOOK.warn))
        names = ", ".join(["off", *styles.available()])
        shell.console.print(f"  {printable(names)}")
        return
    if name != "off":
        text, problem = styles.text_of(name)
        if text is None:
            raise RuntimeError(t(PROBLEMS[problem], name=name))
    path = shell.config_mgr.global_config_path
    try:
        _change, _before, after = file_settings.plan(path, "style", json.dumps(name))
        file_settings.write_text(path, after)
    except file_settings.SettingsError as error:
        raise RuntimeError(str(error)) from error
    shell._reload_settings("style")
    shell.agent.style = name
    shell.console.print(Text(t(NOW, style=name), style=LOOK.warn))
