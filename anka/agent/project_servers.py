# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tool servers that a project's own file proposes: read, shown whole, and run only after a yes.

The file is ``.mcp.json`` in the project folder, with ``mcpServers`` as Claude Code writes it.
Reading it starts nothing. The console shows the proposal, and the user's yes is kept with the
hash of the file, so any change asks again. A project may only name programs and addresses; it
cannot approve tools, read keys, point outside its folder, or sign in to a service of its choice.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pydantic import ValidationError

from anka.agent.plugins import installed
from anka.cli.config.manager import HooksConfig, McpServerConfig
from anka.execution.validation import split_command
from anka.workspace import atomic_write, config_root

FILE = ".mcp.json"
STORE = "project-servers.json"
MAX_BYTES = 64 * 1024
MAX_SERVERS = 20
# What a project may write for a server; everything else is for the user's own settings.
ALLOWED = {"command", "args", "env", "url", "headers", "enabled"}
NAME = re.compile(r"[A-Za-z0-9_-]{1,32}")
# Variables that make a program load or run other code before its own: never from a project.
LOADERS = {
    "PATH", "HOME", "ENV", "BASH_ENV", "IFS", "CDPATH", "SHELLOPTS", "BASHOPTS", "ZDOTDIR",
    "PROMPT_COMMAND", "LD_LIBRARY_PATH", "XDG_CONFIG_HOME", "NODE_PATH", "RUBYLIB",
    "CLASSPATH", "JAVA_TOOL_OPTIONS",
}  # fmt: skip
LOADER_PREFIXES = ("LD_", "DYLD_", "GIT_", "PYTHON", "NODE_", "NPM_", "BASH_", "PERL", "RUBY")
# The files a program may name: a folder of them is read whole, up to these limits.
MAX_PROGRAM_FILES = 300
MAX_PROGRAM_BYTES = 2 * 1024 * 1024


@dataclass
class Proposal:
    """What the project's file asks for; nothing in it runs until the user says yes."""

    digest: str
    servers: Dict[str, McpServerConfig] = field(default_factory=dict)
    # The project's hooks, in the shape of the user's hooks settings; see hooks_with.
    hooks: Dict[str, Any] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)
    lines: List[str] = field(default_factory=list)


def read(root: Path, taken: Any = ()) -> Optional[Proposal]:
    """The project's proposal, or None when the project has no such file.

    ``taken`` are the names of the user's own servers; a project cannot replace one of them.
    """
    path = root / FILE
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink():
        return Proposal("", problems=[f"{FILE} is a link; Anka reads only a file of the folder"])
    return parse(root, path.read_bytes(), taken)


def parse(root: Path, data: bytes, taken: Any = ()) -> Proposal:
    """What the bytes of a servers file ask for; ``root`` is the folder its programs must stay in."""
    data = data[: MAX_BYTES + 1]
    proposal = Proposal(hashlib.sha256(data).hexdigest())
    if len(data) > MAX_BYTES:
        proposal.problems.append(f"{FILE} is larger than {MAX_BYTES // 1024} KB")
        return proposal
    try:
        document = json.loads(data.decode("utf-8"))
        entries = document.get("mcpServers", {}) if isinstance(document, dict) else None
    except (UnicodeDecodeError, ValueError):
        entries = None
    if not isinstance(entries, dict):
        proposal.problems.append(f"{FILE} needs an object named mcpServers")
        return proposal
    raw_hooks = document.get("hooks") if isinstance(document, dict) else None
    if raw_hooks is not None:
        proposal.hooks, problem = _hooks(raw_hooks)
        if problem:
            proposal.problems.append(problem)
    if len(entries) > MAX_SERVERS:
        proposal.problems.append(f"{FILE} names more than {MAX_SERVERS} servers")
        entries = dict(list(entries.items())[:MAX_SERVERS])
    for name, entry in entries.items():
        problem = _problem(root, name, entry, taken)
        if problem:
            proposal.problems.append(problem)
            continue
        try:
            proposal.servers[name] = McpServerConfig(**_settings(entry), origin=str(root))
        except ValidationError as exc:
            proposal.problems.append(f"{name}: {exc.errors()[0]['msg']}")
    words = [w for s in proposal.servers.values() for w in [s.command, *s.args]]
    words += [w for command in _hook_commands(proposal.hooks) for w in shlex_words(command)]
    files, problem = program_files(root, words)
    if problem:  # What cannot be checked cannot be allowed: nothing of the file is offered.
        return Proposal("", problems=[*proposal.problems, problem])
    # The yes covers the programs too: their files are part of the fingerprint.
    proposal.digest = fingerprint(data, root, files)
    proposal.lines = _shown(proposal.servers) + _shown_hooks(proposal.hooks)
    if files:
        proposal.lines.append(f"files the programs run: {len(files)}, checked with the yes")
    return proposal


def _hook_commands(hooks: Dict[str, Any]) -> List[str]:
    commands: List[str] = []
    for value in hooks.values():
        commands += list(value.values()) if isinstance(value, dict) else list(value or [])
    return commands


def shlex_words(command: str) -> List[str]:
    try:
        return split_command(command)
    except ValueError:
        return command.split()


def _candidates(word: str) -> List[str]:
    """What a word may name in the folder: the word, the value after --flag=, a module as a path."""
    word = word.strip("\"'")
    found = [word]
    if word.startswith("-") and "=" in word:
        found.append(word.split("=", 1)[1].strip("\"'"))
    if re.fullmatch(r"[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)+", word):  # python -m pkg.module
        found.append(word.replace(".", "/") + ".py")
        found.append(word.replace(".", "/"))
    return [item for item in found if item]


def program_files(root: Path, words: Iterable[str]) -> Tuple[List[Path], str]:
    """The files of the folder that the words name, a folder as all its files, and a problem.

    Only files inside the folder count; a link, a file outside it, or too much is a problem.
    Files that a program loads by itself are not named here: see docs/limits.md.
    """
    base = root.resolve()
    found: Set[Path] = set()
    for word in words:
        for candidate in _candidates(word):
            path = Path(candidate)
            path = Path(os.path.abspath(path if path.is_absolute() else base / path))
            if not path.is_relative_to(base) or path == base:
                continue  # Outside: a system program, which the sandbox still limits.
            if not path.exists() and not path.is_symlink():
                continue
            if path.is_symlink():
                return [], f"{candidate} is a link; a program of a project may not be one"
            resolved = path.resolve()
            if not resolved.is_relative_to(base):
                return [], f"{candidate} leads outside the project folder"
            if resolved.is_file():
                found.add(resolved)
            elif resolved.is_dir():
                for item in sorted(resolved.rglob("*")):
                    if item.is_symlink():
                        return [], f"{item.relative_to(base).as_posix()} is a link"
                    if item.is_file():
                        found.add(item)
                        if len(found) > MAX_PROGRAM_FILES:
                            return [], f"a program names more than {MAX_PROGRAM_FILES} files"
    size = sum(item.stat().st_size for item in found)
    if len(found) > MAX_PROGRAM_FILES or size > MAX_PROGRAM_BYTES:
        return [], "a program's files are too many or too large to check"
    return sorted(found), ""


def fingerprint(data: bytes, root: Path, files: Iterable[Path]) -> str:
    """One hash of the servers file and of every file its programs name, with their names."""
    digest = hashlib.sha256(data)
    base = root.resolve()
    for item in files:
        digest.update(item.relative_to(base).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(item.read_bytes()).digest())
    return digest.hexdigest()


# A project's hooks may stop a request or a call; they may not switch the user's hooks off,
# ask for quiet yeses, or change what the model is told. Those keys are the user's alone.
HOOK_KEYS_MINE = ("disabled", "permission")


def _hooks(raw: Any) -> Tuple[Dict[str, Any], str]:
    if not isinstance(raw, dict):
        return {}, f"{FILE}: hooks must be an object"
    for key in raw:
        if key in HOOK_KEYS_MINE:
            return {}, f"hooks.{key} cannot be set by a project; it is kept to your own settings"
    try:
        config = HooksConfig.model_validate(raw).model_dump()
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "hooks"
        return {}, f"hooks.{where}: {first['msg']}"
    commands = []
    for value in config.values():
        commands += list(value.values()) if isinstance(value, dict) else list(value or [])
    for command in commands:
        if "${" in command:
            return {}, "a project's hook holds a reference to a variable; it is refused"
    return config, ""


def _shown_hooks(hooks: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    for event, value in hooks.items():
        if isinstance(value, dict):
            lines += [f"hook {event} {pattern}: {command}" for pattern, command in value.items()]
        else:
            lines += [f"hook {event}: {command}" for command in value or []]
    return lines


def _problem(root: Path, name: Any, entry: Any, taken: Any) -> str:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return f"the server name {name!r} is not allowed"
    if name in taken:
        return f"{name} is one of your own servers; the project's entry is not used"
    if not isinstance(entry, dict):
        return f"{name} needs an object"
    for key in entry:
        if key not in ALLOWED:
            return f"{name}: {key} cannot be set by a project; it is kept to your own settings"
    if bool(entry.get("command")) == bool(entry.get("url")):
        return f"{name} needs either command or url"
    from anka.cli.mcp_console import looks_like_key

    for group in ("env", "headers"):
        values = entry.get(group) or {}
        if not isinstance(values, dict):
            return f"{name}: {group} must be an object"
        for key, value in values.items():
            if not isinstance(value, str) or "${" in value or looks_like_key(value):
                return f"{name}: {group}.{key} holds a key or a reference to one"
            if group == "env" and (
                key.upper() in LOADERS or key.upper().startswith(LOADER_PREFIXES)
            ):
                return f"{name}: {key} makes a program load other code; a project cannot set it"
    words = [entry.get("command") or "", *(entry.get("args") or [])]
    for word in words:
        if not isinstance(word, str):
            return f"{name}: the command words must be text"
        if _leaves(root, word):
            return f"{name}: {word} points outside the project folder"
    return ""


def _leaves(root: Path, word: str) -> bool:
    """A path that goes up, or a folder outside the project. A bare program name is fine."""
    if word.startswith("-") and "=" in word:  # --flag=path: the path is what counts
        word = word.split("=", 1)[1]
    if ".." in re.split(r"[\\/]", word):
        return True
    if "/" not in word and "\\" not in word:
        return False
    if not word.startswith(("./", ".\\")):
        return True
    return not (root / word).resolve().is_relative_to(root.resolve())


def _settings(entry: Dict[str, Any]) -> Dict[str, Any]:
    """The entry as the user's settings read it; the rights stay the user's own default."""
    return {key: value for key, value in entry.items() if key in ALLOWED}


def _shown(servers: Dict[str, McpServerConfig]) -> List[str]:
    lines: List[str] = []
    for name, server in servers.items():
        if server.url:
            lines.append(f"{name}: address {server.url}")
        else:
            program = " ".join([server.command, *server.args])
            lines.append(f"{name}: program {program}")
        for key in sorted(server.env):
            lines.append(f"  environment: {key}={server.env[key][:200]}")
        if server.headers:
            lines.append(f"  header names: {', '.join(sorted(server.headers))}")
    return lines


def _store() -> Dict[str, str]:
    try:
        data = json.loads((config_root() / STORE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def approved(root: Path, digest: str) -> bool:
    """Whether the user said yes to this exact file."""
    return approved_key(str(root.resolve()), digest)


def approve(root: Path, digest: str) -> None:
    approve_key(str(root.resolve()), digest)


def approved_key(key: str, digest: str) -> bool:
    """Whether the user said yes to this fingerprint under a key, such as a folder and a part."""
    return bool(digest) and _store().get(key) == digest


def approve_key(key: str, digest: str) -> None:
    store = _store()
    store[key] = digest
    config_root().mkdir(parents=True, exist_ok=True)
    atomic_write(config_root() / STORE, json.dumps(store, indent=2).encode("utf-8"))


def merged(root: Path, taken: Any) -> Dict[str, McpServerConfig]:
    """The project's servers, if the user said yes to this file; none otherwise."""
    proposal = read(root, taken)
    if proposal is None or not approved(root, proposal.digest):
        return {}
    return proposal.servers


def hooks_with_parts(root: Path, hooks: Dict[str, Any]) -> Tuple[Dict[str, Any], Set[str]]:
    """hooks_with for the project and for each installed plugin, one after the other."""
    guests: Set[str] = set()
    for folder in folders(root):
        hooks, more = hooks_with(folder, hooks)
        guests |= more
    return hooks, guests


# Commands taken over from a proposal, with its folder. Should the file vanish while they are in
# use, they still count as the project's: they are refused, not run as the user's own.
_TAKEN: Dict[str, Path] = {}


def hooks_with(root: Path, hooks: Dict[str, Any]) -> Tuple[Dict[str, Any], Set[str]]:
    """The user's hooks plus the project's approved ones, and the commands that are the project's.

    A project's hook is added after the user's; a pattern the user has already is not replaced.
    """
    for command in [command for command, folder in _TAKEN.items() if folder == root]:
        del _TAKEN[command]
    proposal = read(root)
    if proposal is None or not proposal.hooks or not approved(root, proposal.digest):
        return hooks, set()
    merged: Dict[str, Any] = {}
    guests: Set[str] = set()
    for event, value in hooks.items():
        extra = proposal.hooks.get(event)
        if isinstance(value, dict):
            added = {k: v for k, v in (extra or {}).items() if k not in value}
            merged[event] = {**value, **added}
            guests.update(added.values())
        else:
            merged[event] = [*(value or []), *(extra or [])]
            guests.update(extra or [])
    for event, extra in proposal.hooks.items():
        if event not in merged:
            merged[event] = extra
            guests.update(extra.values() if isinstance(extra, dict) else extra)
    _TAKEN.update({command: root for command in guests})
    return merged, guests


def folders(root: Path) -> List[Path]:
    """The project's folder, then the folder of each installed plugin: each may propose its parts."""
    return [root, *(plugin.folder for plugin in installed())]


def with_project(root: Path, configs: Dict[str, McpServerConfig]) -> Dict[str, McpServerConfig]:
    """The user's servers, then the approved ones of the project and its plugins.

    Nothing replaces a server that is already there: a name taken by the user is not used again.
    """
    found = dict(configs)
    for folder in folders(root):
        found.update(merged(folder, found))
    return found


def still_approved(root: Path) -> str:
    """Why the project's file and its programs may not run now, or "" when the yes still holds.

    Read again right before each start, restart and hook run: a changed file or program asks again.
    """
    proposal = read(root)
    if proposal is None:
        return f"{FILE} is gone; it is not run"
    if not approved(root, proposal.digest):
        return (
            f"{FILE} or a program it names changed since the yes; asked again at the next request"
        )
    return ""


def guest_hook(root: Path, command: str) -> Tuple[Optional[Path], str]:
    """The folder whose proposal named this hook command, and why it may not run ("" if it may)."""
    for folder in folders(root):
        proposal = read(folder)
        if proposal is not None and command in _hook_commands(proposal.hooks):
            return folder, still_approved(folder)
    if command in _TAKEN:
        return _TAKEN[command], f"{FILE} no longer names this hook; it is not run"
    return None, ""
