# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/config KEY VALUE and `anka config set`: change one value of the user's own settings file.

Only the user's file in the Anka folder is written, never the project's. A value is checked by the
same schema that loads the file, and the file is written only when it passes. Keys that hold keys,
passwords or server headers are not written here. A setting that weakens a guard is asked about
first, with a plain sentence of what it allows.
"""

from __future__ import annotations

import difflib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from pydantic import BaseModel, ValidationError

from anka.cli.config.manager import AnkaCLIConfig, ConfigError
from anka.cli.language import t

# Settings that hold a secret or a server's headers: they stay in the file, edited by hand.
SECRET_WORDS = ("key", "token", "password", "secret")
BY_HAND = ("endpoints", "mcp_servers")
# Certainly harmless: nothing starts, sends, spends or lets anything through.
# private_files only hides files from the model, so it lets nothing through either.
HARMLESS = frozenset(
    {
        "agents.crew_rounds",
        "images.price_asked",  # Only whether the price question was asked.
        "agents.crew_questions",
        "agents.crew_minutes",
        "agents.lead_questions",
        "agents.lead_reworks",
        "effort",
        "keep_ready",
        "notify",
        "notify_sound",
        "quiet_hours",
        "suggest_skills",
        "suggest_next",
        "plain_text",
        "starts",
        "desktop_close",
        "menu_bar",
        "appearance",
        "tips",
        "editing",
        "private_files",
        "never_write",
        "keys",
        "log_detail",
        "status_line",
        "style",
        "voice.speak",
        "voice.model",
        "voice.language",
    }
)
# Settings that the running console reads again at once; the others take effect at the next start.
LIVE_SETTINGS = frozenset(
    {
        "budget.max_usd_per_task",
        "effort",
        "git.auto_commit",
        "stay_awake",
        "voice.speak",
        "voice.model",
        "voice.language",
    }
)
# Numbers that only limit: a change asks when it raises the limit, and not when it lowers it.
LOWER = {
    "budget.max_usd_per_task": "Anka may spend up to {value} dollars on one task, and you pay.",
    "budget.pr_reviews_per_day": "Anka may review up to {value} new pull requests a day, each costing tokens.",
    "validation.max_repairs": "Anka may try to repair a change up to {value} times, each try costing tokens.",
    "unattended.attempts": "An unattended task may take up to {value} attempts, each costing tokens.",
    "agents.at_once": "Up to {value} sub-agents may run at once, each spending tokens.",
    "agents.crew_budget": "A crew run may spend up to {value} dollars, and you pay.",
    "agents.sessions_at_once": "Up to {value} background sessions may run at once, each spending tokens and money.",
}
# Everything else asks with a plain sentence of what it allows. Every leaf of the schema must be in
# HARMLESS, LOWER or here (or BY_HAND): tests/unit/test_config_set.py checks it.
ASKS: Dict[str, str] = {}


def _asks(names: Any, sentence: str) -> None:
    for name in names:
        ASKS[name] = sentence


_asks(
    [
        "validation.commands",
        "validation.behaviour",
        "validation.examples",
        "format",
        "lint",
        "lsp",
        *(f"hooks.{name}" for name in ("before_tool", "after_tool", "done", "session_start")),
        *(f"hooks.{name}" for name in ("prompt", "needs_input", "compact", "permission")),
        *(
            f"hooks.{name}"
            for name in ("session_end", "helper_start", "helper_end", "file_changed")
        ),
    ],
    "Anka will start these programs itself: {value}.",
)
_asks(["hooks.disabled"], "Anka will not run these hooks of yours: {value}.")
_asks(["browser"], "Anka will start this browser to look at pages: {value}.")
_asks(["copy.setup"], "Each fresh copy of the project will run these commands: {value}.")
_asks(["copy.files"], "Each fresh copy will get these ignored files copied in: {value}.")
_asks(
    [
        "permissions.deny",
        "permissions.ask",
        "permissions.allow",
        "project_permissions.deny",
        "project_permissions.ask",
        "project_permissions.ignored",
    ],
    "These rules change what Anka may do without asking: {value}.",
)
_asks(
    ["search.engine", "search.url", "update_check", "packages.check"],
    "Anka may then send requests over the network: {value}.",
)
_asks(
    [
        "unattended.retry_model",
        "unattended.parallel",
        "unattended.trajectories",
        "unattended.wait_for_free_hours",
        "unattended.ask",
    ],
    "Unattended work may then run differently, with nobody watching: {value}.",
)
_asks(
    [
        *(
            f"models.{job}"
            for job in (
                "plan",
                "write",
                "subagents",
                "review",
                "summary",
                "approve",
                "easy",
                "stronger",
            )
        ),
        "fallback_models",
    ],
    "Anka will send these jobs to this model: {value}.",
)
_asks(
    ["privacy.hosted", "privacy.providers"],
    "This changes which providers may get your requests: {value}.",
)
_asks(["instructions.others"], "Anka will read the rule files of other tools: {value}.")
_asks(["memory"], "Anka will keep notes for later conversations: {value}.")
_asks(["git.auto_commit"], "Anka will commit its changes to git by itself: {value}.")
_asks(["validation.second_look"], "Anka will ask the model to check each change again: {value}.")
_asks(["validation.timeout_seconds"], "A check or a test may run for {value} seconds.")
_asks(["stay_awake"], "The computer may be kept awake while Anka works: {value}.")
_asks(
    ["keep_conversations_days"],
    "Anka may remove conversations not used for {value} days, for good, after asking you once.",
)
_asks(
    ["sharing.target", "sharing.server"],
    "A shared conversation goes to {value}, where anyone with the link can read it.",
)
_asks(
    ["knowledge_base", "knowledge_base.server", "knowledge_base.tool", "knowledge_base.price"],
    "The model may search a paid knowledge base: {value}; each search is asked first, with its price.",
)
_asks(
    ["agents.easy_first"],
    "Easy requests in /model auto start on the cheaper model you named, and move to the stronger one after a failed check: {value}.",
)
_asks(
    ["format_projects", "format_declined"],
    "The formatters you said yes or no to, per project folder, are kept in your own file: {value}.",
)
_asks(
    ["sync_folder"],
    "Notes and skills are copied to this folder, and may leave this computer: {value}.",
)
_asks(
    ["conversation_script"],
    "Each finished conversation goes to this command, which keeps it: {value}.",
)
# The guards, with the sentences that were shown before they could change.
ASKS.update(
    {
        # Turning the audit log off gives up the record of what Anka did: always asked, and refused
        # where a computer or company rule keeps it on (see plan).
        "audit": "Anka will stop writing the audit log of what it does, so there is no record of it.",
        "agents.model_approves": "A model may then allow plain questions for you, once each, with no question to you.",
        "sandbox.allowed_hosts": "Commands that use the network may then reach: {value}, on port 443 only.",
        "sandbox.unattended": "Unattended runs may then use those hosts; nobody is there to see what they reach.",
        "unattended.mcp_servers": "Unattended runs may then use these MCP servers without a question: {value}.",
        "diff_tool": "/diff tool will open the changes in the program {value}, which runs on this computer.",
        "site_check": "Set to auto, Anka tries a changed web page by itself, once you said yes to its server: {value}.",
        "images.provider": "Pictures will be sent to the picture provider {value} when you ask for one.",
        "images.base_url": "Pictures and their words will go to the address {value}, when you ask for one.",
        "images.model": "The picture model {value} will be used for each picture you ask for, and it costs there.",
        "images.price_usd": "The price {value} dollars per picture is only shown to you; nothing is charged by it.",
    }
)
GENERAL = "This changes how Anka protects your computer or your money: {value}."
NOT_SET = "(not set)"


class SettingsError(RuntimeError):
    """A change that is not made, with the reason in plain words."""


@dataclass(frozen=True)
class Change:
    key: str
    old: str
    new: str
    question: str  # Empty, or the sentence to ask before the change is made.


def leaves(model: type = AnkaCLIConfig, prefix: str = "") -> List[str]:
    """Every setting name, such as budget.max_usd_per_task; a dict or list is one setting."""
    names: List[str] = []
    for field_name, field in model.model_fields.items():
        name = field.alias or field_name  # The name the file uses, such as copy for copy_.
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            names += leaves(annotation, f"{prefix}{name}.")
        else:
            names.append(f"{prefix}{name}")
    return names


def nearest(key: str) -> List[str]:
    return difflib.get_close_matches(key, leaves(), n=3, cutoff=0.5)


def parse(text: str) -> Any:
    """A value as YAML reads it: true, 2.5, off, [a, b]; text stays text."""
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SettingsError(t("This value cannot be read: {text}", text=text)) from exc


def current(config: AnkaCLIConfig, key: str) -> str:
    """The value a setting has now, as the console shows it."""
    value: Any = config.model_dump()
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return NOT_SET
        value = value[part]
    return NOT_SET if value is None else shown(value)


def shown(value: Any) -> str:
    """A value on one line, as YAML writes it; the end marker of a scalar is not part of it."""
    text = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True)
    return " ".join(line for line in text.splitlines() if line != "...").strip()


def check_key(key: str) -> None:
    if key not in leaves():
        names = nearest(key)
        if names:
            raise SettingsError(
                t("Unknown setting {key}. Did you mean: {names}?", key=key, names=", ".join(names))
            )
        raise SettingsError(t("Unknown setting {key}.", key=key))
    if key.split(".")[0] in BY_HAND:
        raise SettingsError(
            t(
                "{key} is written by hand in {file}: it may hold keys or headers.",
                key=key,
                file="anka.yaml",
            )
        )
    if any(word in key.lower() for word in SECRET_WORDS):
        raise SettingsError(t("A key or a password is not written with /config."))


def _question(key: str, value: Any, raw: Dict[str, Any]) -> str:
    """The sentence to ask before a change, or nothing for a harmless one or a lower limit."""
    if key in HARMLESS:
        return ""
    if key == "audit" and value is True:
        return ""  # Writing more of the record needs no question.
    if key in LOWER:
        before = _number(current(AnkaCLIConfig.model_validate(raw), key))
        if isinstance(value, (int, float)) and before is not None and value <= before:
            return ""
        return t(LOWER[key], value=shown(value))
    return t(ASKS.get(key, GENERAL), value=shown(value))


def _number(text: str) -> Optional[float]:
    try:
        return float(text)
    except ValueError:
        return None


def plan(path: Path, key: str, text: str) -> Tuple[Change, Optional[str], str]:
    """Check a change; return it, the file's exact text before (None: no file), and the text after.

    Nothing is written here.
    """
    check_key(key)
    value = parse(text)
    if key == "audit" and value is False:
        from anka.company import rules as company_rules

        try:
            kept = company_rules.keeps_audit_on()
        except company_rules.RulesError as exc:
            raise SettingsError(str(exc)) from exc
        if kept:
            raise SettingsError(
                t("A company or computer rule keeps the audit log on, so it cannot be turned off.")
            )
    raw = _read(path)
    if raw is None:
        raise SettingsError(
            t(
                "{file} has comments: /config would write it again without them. Change it by hand.",
                file=str(path),
            )
        )
    updated = _with(raw, key.split("."), value)
    try:
        AnkaCLIConfig.model_validate(updated)
    except ValidationError as exc:
        problems = [error for error in exc.errors() if _under(error, key)]
        message = "; ".join(f"{error['msg']}" for error in (problems or exc.errors()))
        raise SettingsError(
            t("The value is not valid for {key}: {problem}", key=key, problem=message)
        ) from exc
    old = current(AnkaCLIConfig.model_validate(raw), key)
    new = shown(value)
    question = _question(key, value, raw)
    after = yaml.safe_dump(updated, sort_keys=False, allow_unicode=True)
    before = path.read_text(encoding="utf-8") if path.exists() else None
    return Change(key, old, new, question), before, after


def plan_server(
    path: Path, name: str, server: Optional[Dict[str, Any]], text: Optional[str] = None
) -> Tuple[Optional[str], str]:
    """The file's text before, and after one MCP server is added (a dict) or removed (None).

    Only the server's own lines are inserted or deleted; every other line stays as the user wrote
    it. A block that is not in the usual form is refused, and the user changes it by hand.
    Nothing is written here.
    """
    before = read_text(path) if text is None else text  # A text given: the file as it would be.
    lines = (before or "").splitlines(keepends=True)
    if server is None:
        lines = _without_server(lines, name)
    else:
        lines = _with_server(lines, name, server)
    after = "".join(lines)
    try:
        raw = yaml.safe_load(after) or {}
        AnkaCLIConfig.model_validate(raw)
        # The lines were changed as text: what they now say must be exactly what was meant.
        meant = yaml.safe_load(before or "") or {}
        servers = {key: value for key, value in (meant.get("mcp_servers") or {}).items()}
        servers.pop(name, None)
        servers.update({name: server} if server is not None else {})
        same = {k: v for k, v in raw.items() if k != "mcp_servers"} == {
            k: v for k, v in meant.items() if k != "mcp_servers"
        }
        if not same or (raw.get("mcp_servers") or {}) != servers:
            raise SettingsError(
                t("The servers are written in a form Anka does not change: change it by hand.")
            )
    except (ValidationError, yaml.YAMLError) as exc:
        problem = " ".join(str(exc).split())[:300]
        raise SettingsError(t("The server is not valid: {problem}", problem=problem)) from exc
    return before, after


SERVERS_LINE = re.compile(r"^mcp_servers:[ \t]*$")
EMPTY_SERVERS_LINE = re.compile(r"^mcp_servers:[ \t]*\{[ \t]*\}[ \t]*$")


def _block_end(lines: List[str], start: int) -> int:
    """The first line after ``start`` that is not indented: the end of the block that starts there."""
    end = start + 1
    while end < len(lines) and (lines[end].strip() == "" or lines[end].startswith(" ")):
        end += 1
    while end > start + 1 and lines[end - 1].strip() == "":
        end -= 1
    return end


def _with_server(lines: List[str], name: str, server: Dict[str, Any]) -> List[str]:
    dumped = yaml.safe_dump({name: server}, sort_keys=False, allow_unicode=True)
    block = ["  " + line + "\n" for line in dumped.splitlines()]
    if lines and not lines[-1].endswith("\n"):
        lines = [*lines[:-1], lines[-1] + "\n"]
    for index, line in enumerate(lines):
        if SERVERS_LINE.match(line.rstrip("\n")):
            end = _block_end(lines, index)
            return [*lines[:end], *block, *lines[end:]]
        if EMPTY_SERVERS_LINE.match(line.rstrip("\n")):
            return [*lines[:index], "mcp_servers:\n", *block, *lines[index + 1 :]]
        if line.startswith("mcp_servers:"):
            raise SettingsError(
                t("The servers are written in a form Anka does not change: change it by hand.")
            )
    return [*lines, "mcp_servers:\n", *block]


def _without_server(lines: List[str], name: str) -> List[str]:
    """The lines without one server; the block itself goes when no other server is left in it."""
    index = next((i for i, line in enumerate(lines) if SERVERS_LINE.match(line.rstrip("\n"))), None)
    if index is None:
        return lines
    end = _block_end(lines, index)
    keys = [i for i in range(index + 1, end) if re.match(r"^ {2}\S", lines[i])]
    starts = [i for i in keys if re.match(rf"^ {{2}}{re.escape(name)}:", lines[i])]
    if not starts:
        return lines
    first = starts[0]
    stop = next((i for i in keys if i > first), end)
    kept = lines[:first] + lines[stop:]
    if any(i not in range(first, stop) for i in keys):
        return kept
    return kept[:index] + kept[index + 1 :]  # No server is left: the empty block goes too.


def read_text(path: Path) -> Optional[str]:
    """The file's exact text, or None when there is no file."""
    return path.read_text(encoding="utf-8") if path.exists() else None


def write_text(path: Path, text: Optional[str]) -> None:
    """Write the exact text at once, or remove the file for None; the old file stays if this fails."""
    if text is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".anka-", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temporary, path)


def _read(path: Path) -> Optional[Dict[str, Any]]:
    """The file as a dictionary; None when it has comments, which a rewrite would lose."""
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if any(line.lstrip().startswith("#") for line in text.splitlines()) or " #" in text:
        return None
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} cannot be read: {' '.join(str(exc).split())}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(t("{path} must contain settings such as budget:", path=path))
    return raw


def _with(raw: Dict[str, Any], parts: List[str], value: Any) -> Dict[str, Any]:
    updated = dict(raw)
    node = updated
    for part in parts[:-1]:
        child = node.get(part)
        node[part] = dict(child) if isinstance(child, dict) else {}
        node = node[part]
    node[parts[-1]] = value
    return updated


def _under(error: Dict[str, Any], key: str) -> bool:
    location = ".".join(str(part) for part in error.get("loc", ()))
    return location == key or location.startswith(key + ".") or key.startswith(location)


def plan_block(path: Path, key: str, value: Optional[Dict[str, Any]]) -> Tuple[Optional[str], str]:
    """The file's text before and after a top-level block is set (a dict) or removed (None).

    Only that block's own lines change; every other line stays as the user wrote it. Nothing is
    written here.
    """
    before = read_text(path)
    lines = _without_block((before or "").splitlines(keepends=True), key)
    if value is not None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False))
    after = "".join(lines)
    try:
        raw = yaml.safe_load(after) or {}
        meant_all = yaml.safe_load(before or "") or {}
        AnkaCLIConfig.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        raise SettingsError(t("The settings file cannot be read: {key}", key=key)) from exc
    meant = {k: v for k, v in meant_all.items() if k != key}
    if value is not None:
        meant[key] = value
    if raw != meant:
        raise SettingsError(t("The settings file has a form Anka does not change: {key}", key=key))
    return before, after


def _without_block(lines: List[str], key: str) -> List[str]:
    kept: List[str] = []
    skipping = False
    for line in lines:
        if line.startswith(f"{key}:"):
            skipping = True
            continue
        if skipping and (line[:1] in (" ", "\t") or not line.strip()):
            continue
        skipping = False
        kept.append(line)
    return kept
