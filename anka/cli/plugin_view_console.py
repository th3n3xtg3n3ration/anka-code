# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/views`: the pages, panels and commands of installed plugins, in the console.

A page opens in the browser like an answer's page; a panel prints its lines; a command fills
the input line with its prompt and is never sent by Anka. Nothing of a plugin is run.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.agent import answer_page, plugin_views
from anka.agent.plugin_views import Panel
from anka.agent.plugins import installed
from anka.cli.language import t


@dataclass(frozen=True)
class Outcome:
    lines: List[str]
    opened: Optional[Path] = None  # A page's file, opened in the browser by the console.
    fill: Optional[str] = None  # A command's prompt, put in the input line; not sent.


def installed_views() -> List[tuple]:
    """Each installed plugin's folder with its views."""
    found = []
    for plugin in installed():
        views = plugin_views.read(plugin.folder, plugin.name)
        if views.shows() or views.problems:
            found.append((plugin.folder, views))
    return found


def _find(ref: str, kind: str):
    """The item named plugin:name, of one kind (pages, panels or commands)."""
    plugin, _, name = ref.partition(":")
    for folder, views in installed_views():
        for item in getattr(views, kind):
            if item.plugin == plugin and item.name == name:
                return folder, item
    raise RuntimeError(
        t("There is no {kind} named {ref}; /views lists them", kind=kind[:-1], ref=ref)
    )


def items() -> List[Dict[str, Any]]:
    """The same views as a list of plain data, for the desktop window to draw."""
    found: List[Dict[str, Any]] = []
    for _folder, views in installed_views():
        for page in views.pages:
            found.append({"kind": "page", "ref": f"{page.plugin}:{page.name}", "title": page.title})
        for panel in views.panels:
            rows = [{"label": label, "text": text} for label, text in panel.rows]
            found.append(
                {
                    "kind": "panel",
                    "ref": f"{panel.plugin}:{panel.name}",
                    "title": panel.title,
                    "rows": rows,
                }
            )
        for command in views.commands:
            found.append(
                {
                    "kind": "command",
                    "ref": f"{command.plugin}:{command.name}",
                    "title": command.title,
                }
            )
        for problem in views.problems:
            # A view that was refused says why, so the user is not left to wonder where it is.
            found.append({"kind": "problem", "ref": "", "title": str(problem)[:300]})
    return found[:60]


def page_html(ref: str) -> Tuple[str, str]:
    """The title and HTML of a plugin's page; an error when it is missing or too large."""
    folder, page = _find(ref, "pages")
    html = plugin_views.page_html(folder, page)
    if not html:
        raise RuntimeError(t("The page {ref} is missing or too large", ref=ref))
    return page.title, html


def command_prompt(ref: str, text: str) -> str:
    """The prompt of a plugin's command with the user's words in it; never sent by Anka."""
    _folder, command = _find(ref, "commands")
    return plugin_views.filled(command, text)


def listing() -> List[str]:
    lines: List[str] = []
    for _folder, views in installed_views():
        for page in views.pages:
            lines.append(f"{page.plugin}:{page.name}  {t('page')}  {page.title}")
        for panel in views.panels:
            lines.append(f"{panel.plugin}:{panel.name}  {t('panel')}  {panel.title}")
        for command in views.commands:
            lines.append(f"{command.plugin}:{command.name}  {t('command')}  {command.title}")
    return lines or [t("No plugin brings a page, a panel or a command.")]


def run(argument: str) -> Outcome:
    """Carry out one `/views` request; the console prints the lines and does the rest."""
    words = argument.split(None, 1)
    if not words:
        return Outcome(listing())
    verb, rest = words[0], (words[1] if len(words) > 1 else "")
    if verb == "open":
        folder, page = _find(rest.strip(), "pages")
        html = plugin_views.page_html(folder, page)
        if not html:
            raise RuntimeError(t("The page {ref} is missing or too large", ref=rest.strip()))
        target = answer_page.save(
            f"plugin-{page.plugin}-{page.name}", answer_page.file_document(html, page.title)
        )
        return Outcome([t("Opened the page")], opened=target)
    if verb == "panel":
        _folder, panel = _find(rest.strip(), "panels")
        return Outcome(_panel_lines(panel))
    if verb == "run":
        ref, _, words_for_prompt = rest.partition(" ")
        _folder, command = _find(ref.strip(), "commands")
        prompt = plugin_views.filled(command, words_for_prompt)
        return Outcome([t("Not sent: press Enter to send it, or change it first.")], fill=prompt)
    raise RuntimeError(
        t(
            "Say /views, /views open PLUGIN:PAGE, /views panel PLUGIN:PANEL or /views run PLUGIN:COMMAND TEXT"
        )
    )


def _panel_lines(panel: Panel) -> List[str]:
    lines = [panel.title]
    lines.extend(f"  {label}: {text}" for label, text in panel.rows)
    return lines


__all__ = ["Outcome", "listing", "run"]
