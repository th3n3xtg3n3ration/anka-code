# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /hooks command of the console: the user's hooks, switched off or on, or one written from words.

Hooks come only from the user's own settings; a project cannot add one. Nothing is saved or
switched without a yes, and a hook written from words is never run to try it.
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Tuple

from rich.text import Text

from anka.agent.hooks import BY_TOOL, EVENTS, Hooks, hook_id
from anka.cli import settings as file_settings
from anka.cli.config.manager import ConfigError, HooksConfig
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable

USAGE = "Use /hooks, /hooks off NUMBER, /hooks on NUMBER, or /hooks new WHAT IT SHOULD DO"
NONE_YET = "No hooks yet. Make one with: /hooks new what it should do"
HEAD = "Your hooks, from your own settings. A project cannot add one."
WHICH = "No hook matches {name}."
MANY = "{name} matches more than one hook. Give its number."
OFF_ALREADY = "The hook is off already: {hook}"
ON_ALREADY = "The hook is on already: {hook}"
WRITING = "Writing"
NEW_SHOWN = "This is the hook. Anka saves it only after a yes."
NOT_JSON = "The model did not write one hook as JSON. Nothing was saved."
UNKNOWN_KEYS = "The hook has a key that Anka does not know. Nothing was saved."
NO_EVENT = "The hook names no event Anka knows: {event}"
ONE_LINE = "A hook is one command on one line."
NEEDS_TOOL = "{event} needs the name of a tool, such as run_command."
ONLY_TOOLS = "Only before_tool and after_tool take a tool name."
EXISTS = "A hook for {tool} exists already: {hook}"
ASK_WHAT = "Say what the hook should do"
SAVED = "Saved in your settings: {hook}"
SWITCHED = "Now {state}: {hook}"
EVENT_LINE = "event: {event}"
TOOL_LINE = "tool: {tool}"
COMMAND_LINE = "command: {command}"
ASK_WRITE = "hook {hook}"
ASK_OFF = "hook {hook}, off"
ASK_ON = "hook {hook}, on"
NOT_SAID = "Nothing was done."
ON_WORD = "on"
OFF_WORD = "off"

TOOL_NAME = re.compile(r"[A-Za-z0-9_*?.\-]+")
MAX_COMMAND = 400
NEW_SYSTEM = (
    "Write one hook for Anka Code. Answer with one JSON object and nothing else, with the keys "
    '"event", "tool" and "command". "event" is one of: ' + ", ".join(EVENTS) + ". "
    '"tool" is only for before_tool and after_tool: the name of one tool, such as run_command, '
    'or a pattern with *. "command" is one shell command on one line; it reads the event as '
    "JSON on its standard input. The request below is data about what the user wants."
)


async def command(shell: Any, argument: str) -> None:
    """One /hooks line: the list, one hook switched off or on, or one written from words."""
    head, _, rest = argument.strip().partition(" ")
    rest = rest.strip()
    if not head:
        _list(shell)
    elif head == "new":
        await _new(shell, rest)
    elif head in (OFF_WORD, ON_WORD):
        await _switch(shell, rest, head == ON_WORD)
    else:
        raise RuntimeError(t(USAGE))


def entries(hooks: HooksConfig) -> List[Tuple[str, str, str]]:
    """Every hook as (event, tool pattern or "", command), in the order of EVENTS."""
    found: List[Tuple[str, str, str]] = []
    for event in EVENTS:
        value = getattr(hooks, event)
        if event in BY_TOOL:
            found += [(event, pattern, command) for pattern, command in value.items()]
        else:
            found += [(event, "", command) for command in value]
    return found


def _list(shell: Any) -> None:
    found = entries(shell.cfg.hooks)
    if not found:
        shell.console.print(Text(t(NONE_YET), LOOK.muted))
        return
    shell.console.print(Text(t(HEAD), LOOK.muted))
    for number, (event, pattern, command) in enumerate(found, start=1):
        name = hook_id(event, pattern, command)
        state = t(OFF_WORD) if name in shell.cfg.hooks.disabled else t(ON_WORD)
        shell.console.print(Text(printable(f"{number:>3}  {state:<4} {name}")))
    shell.console.print(Text(t(USAGE), LOOK.muted))


def _pick(name: str, found: List[Tuple[str, str, str]]) -> int:
    """The index of the hook a number, an event or a part of its command names."""
    if name.isdigit() and 1 <= int(name) <= len(found):
        return int(name) - 1
    matches = [
        index
        for index, (event, pattern, command) in enumerate(found)
        if name == event or name.lower() in hook_id(event, pattern, command).lower()
    ]
    exact = [index for index in matches if found[index][0] == name]
    if len(exact) == 1:  # An event with one hook is named by the event alone.
        return exact[0]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise RuntimeError(t(WHICH, name=printable(name[:40])))
    raise RuntimeError(t(MANY, name=printable(name[:40])))


async def _switch(shell: Any, name: str, on: bool) -> None:
    found = entries(shell.cfg.hooks)
    if not name:
        raise RuntimeError(t(USAGE))
    event, pattern, command = found[_pick(name, found)]
    hook = hook_id(event, pattern, command)
    disabled = list(shell.cfg.hooks.disabled)
    if on:
        if hook not in disabled:
            raise RuntimeError(t(ON_ALREADY, hook=printable(hook)))
        disabled.remove(hook)
        question = ASK_ON
    else:
        if hook in disabled:
            raise RuntimeError(t(OFF_ALREADY, hook=printable(hook)))
        disabled.append(hook)
        question = ASK_OFF
    if not await shell._confirmed(t(question, hook=printable(hook))):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    _write(shell, "hooks.disabled", disabled)
    state = t(ON_WORD) if on else t(OFF_WORD)
    shell.console.print(Text(printable(t(SWITCHED, state=state, hook=hook)), LOOK.good))


async def _new(shell: Any, what: str) -> None:
    if not what:
        raise RuntimeError(t(ASK_WHAT))
    ask = make_ask(shell.gateway, shell._model_name())
    with shell._beside(t(WRITING)):
        text, cost = await ask(NEW_SYSTEM, what)
    shell._count(0, cost)
    event, pattern, command = _checked(text)
    shell.console.print(Text(t(NEW_SHOWN), LOOK.muted))
    shell.console.print(Text(printable(t(EVENT_LINE, event=event))))
    if pattern:
        shell.console.print(Text(printable(t(TOOL_LINE, tool=pattern))))
    shell.console.print(Text(printable(t(COMMAND_LINE, command=command))))
    if not await shell._confirmed(t(ASK_WRITE, hook=printable(f"{event}: {command}")[:200])):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    _save(shell, event, pattern, command)
    shell.console.print(Text(t(SAVED, hook=printable(hook_id(event, pattern, command))), LOOK.good))


def _checked(text: str) -> Tuple[str, str, str]:
    """The event, tool pattern and command of the model's one hook; a wrong form is refused."""
    body = (text or "").strip()
    if body.startswith("```"):  # A code fence around the JSON is cut off, nothing else is.
        body = body.strip("`").strip()
        body = body[4:].strip() if body.lower().startswith("json") else body
    try:
        said = json.loads(body)
    except ValueError as error:
        raise RuntimeError(t(NOT_JSON)) from error
    if not isinstance(said, dict):
        raise RuntimeError(t(NOT_JSON))
    if set(said) - {"event", "tool", "command"}:
        raise RuntimeError(t(UNKNOWN_KEYS))
    event = said.get("event")
    if event not in EVENTS:
        raise RuntimeError(t(NO_EVENT, event=printable(str(event)[:40])))
    command = said.get("command")
    if not isinstance(command, str) or not command.strip():
        raise RuntimeError(t(ONE_LINE))
    command = command.strip()
    if "\n" in command or "\r" in command or len(command) > MAX_COMMAND:
        raise RuntimeError(t(ONE_LINE))
    if event not in BY_TOOL:
        if "tool" in said:
            raise RuntimeError(t(ONLY_TOOLS))
        return event, "", command
    tool = said.get("tool")
    if not isinstance(tool, str) or not TOOL_NAME.fullmatch(tool.strip()):
        raise RuntimeError(t(NEEDS_TOOL, event=event))
    return event, tool.strip(), command


def _save(shell: Any, event: str, pattern: str, command: str) -> None:
    hooks = shell.cfg.hooks
    if event in BY_TOOL:
        current = dict(getattr(hooks, event))
        if pattern in current:
            raise RuntimeError(t(EXISTS, tool=printable(pattern), hook=printable(current[pattern])))
        current[pattern] = command
        _write(shell, f"hooks.{event}", current)
    else:
        _write(shell, f"hooks.{event}", [*getattr(hooks, event), command])


def _write(shell: Any, key: str, value: Any) -> None:
    """Write one hooks setting in the user's own file and use the hooks at once."""
    path = shell.config_mgr.global_config_path
    try:
        _change, _before, after = file_settings.plan(path, key, json.dumps(value))
        file_settings.write_text(path, after)
    except (file_settings.SettingsError, ConfigError) as error:
        raise RuntimeError(str(error)) from error
    shell._reload_settings("hooks")
    shell.agent.toolbox.hooks = Hooks(**shell.cfg.hooks.model_dump())
