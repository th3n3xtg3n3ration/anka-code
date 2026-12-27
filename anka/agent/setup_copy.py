# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Fresh copies that set themselves up: the files and commands a copy needs, after it is made.

The setup comes from the settings (``copy.setup`` and ``copy.files``, in the user's file or in
the project's .anka.yaml once the project is trusted) or from the user's answer to a proposal.
The proposal is made from the lock files of the project and is only kept after a yes.
Commands run in the copy through the same sandbox, proxy and rules as ``run_command``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, List, Set, Tuple

import yaml

from anka.agent.policy import policy_from
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.cli.language import t
from anka.conversation.tools import SENSITIVE_NAMES, secret_files
from anka.execution.isolation import commands_isolated, run_isolated, user_environment
from anka.execution.netproxy import NetProxy, net_unavailable_reason
from anka.execution.process import GIT, shell_command
from anka.workspace import config_root

SECONDS = 300  # A setup that takes longer is stopped and told.
MAX_FILES = 500
MAX_LOG_CHARS = 200_000
STORE = "copies.json"
# Lock file of the project, and the setup that installs from it. The first match of each kind counts.
PROPOSALS = (
    ("package-lock.json", "npm ci"),
    ("uv.lock", "uv sync"),
    ("Cargo.lock", "cargo fetch"),
    ("go.mod", "go mod download"),
    ("Gemfile.lock", "bundle install"),
    ("composer.lock", "composer install"),
)


def proposal(main: Path) -> List[str]:
    """The setup a project's lock files suggest; nothing runs from this alone."""
    return [command for name, command in PROPOSALS if (main / name).is_file()]


def _key(main: Path) -> str:
    return str(Path(main).resolve())


def _load() -> Dict[str, Any]:
    try:
        data = json.loads((config_root() / STORE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(main: Path) -> Dict[str, Any]:
    """What the user answered for this project: ``setup`` (commands), ``shown`` (proposal given)."""
    found = _load().get("projects", {}).get(_key(main))
    return found if isinstance(found, dict) else {}


def remember(main: Path, **values: Any) -> None:
    """Keep the user's answer for this project in the user's own folder, not in the project."""
    data = _load()
    projects = data.get("projects") if isinstance(data.get("projects"), dict) else {}
    entry = {**_entry(main), **values}
    projects[_key(main)] = entry
    folder = config_root()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / f".{STORE}.{os.getpid()}.tmp"
    temp.write_text(json.dumps({"projects": projects}, indent=2), encoding="utf-8")
    os.replace(temp, folder / STORE)


def _personal_files(main: Path) -> Set[str]:
    """Sensitive files the user named by their exact path in their own settings file."""
    try:
        parsed = yaml.safe_load(ConfigManager(workspace_path=main).global_config_path.read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return set()
    section = parsed.get("copy") if isinstance(parsed, dict) else None
    names = section.get("files", []) if isinstance(section, dict) else []
    return {str(name) for name in names if isinstance(name, str)}


def settings(main: Path) -> Tuple[List[str], List[str]]:
    """The commands and file patterns for copies of this project; the user's answer comes first."""
    saved = _entry(main).get("setup")
    config = ConfigManager(workspace_path=main).load_config().copy_
    setup = saved if isinstance(saved, list) else list(config.setup)
    return [str(command) for command in setup], list(config.files)


def _ignored(main: Path) -> Callable[[Path], bool]:
    """Whether Git ignores a file, so that a copy of it is no change of the project."""
    done = subprocess.run(
        [*GIT, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
        cwd=main,
        capture_output=True,
        timeout=60,
    )
    names = {os.fsdecode(name).rstrip("/") for name in done.stdout.split(b"\0") if name}
    return lambda relative: any(
        "/".join(relative.parts[:count]) in names for count in range(1, len(relative.parts) + 1)
    )


def copy_files(main: Path, copy: Path, patterns: List[str], exact: Set[str]) -> List[str]:
    """Copy git-ignored files the patterns name from the main folder into a copy; told in lines."""
    lines: List[str] = []
    copied = 0
    ignored = _ignored(main)
    for pattern in patterns:
        if os.path.isabs(pattern) or ".." in Path(pattern).parts:
            lines.append(t("skipped {pattern}: only files inside the project", pattern=pattern))
            continue
        for path in main.glob(pattern):
            if copied >= MAX_FILES:
                return [*lines, t("stopped after {count} files", count=MAX_FILES)]
            relative = path.relative_to(main)
            if ".git" in relative.parts or path.is_symlink() or not path.is_file():
                continue
            if not ignored(relative):  # Git would take it for a change made in the copy.
                continue
            # A folder that is a link out of the project would bring in files from elsewhere.
            if not path.resolve().is_relative_to(main.resolve()):
                continue
            if SENSITIVE_NAMES.search(path.name) and relative.as_posix() not in exact:
                lines.append(
                    t(
                        "not copied {name}: a secret file, name it in your settings",
                        name=relative.as_posix(),
                    )
                )
                continue
            target = copy / relative
            if target.exists() or target.is_symlink():
                continue
            if not target.parent.resolve().is_relative_to(copy.resolve()):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied += 1
    return [*lines, t("copied {count} files", count=copied)] if copied else lines


def _run(copy: Path, command: str, config: Any, log: Path) -> str:
    """Run one setup command in the copy; returns one line for the user."""
    verdict = policy_from(config).command(command, "net")
    if verdict.level == "deny":
        return t("{command}: refused by a rule", command=command)
    if verdict.level == "ask":
        return t("{command}: a rule asks first, so it did not run", command=command)
    if not commands_isolated():
        return t("{command}: no sandbox is available, so it did not run", command=command)
    hosts = [] if net_unavailable_reason() else list(config.sandbox.allowed_hosts)
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="anka-setup-") as scratch:
            with NetProxy(hosts) if hosts else nullcontext() as proxy:
                result = run_isolated(
                    shell_command(command),
                    copy,
                    Path(scratch),
                    SECONDS,
                    {**user_environment(), **(proxy.environment() if proxy else {})},
                    writable=[copy],
                    hidden=secret_files(copy),
                    proxy_port=proxy.port if proxy else None,
                )
    except (RuntimeError, OSError) as exc:
        return t("{command}: {problem}", command=command, problem=" ".join(str(exc).split()))
    log.write_text(result.output[-MAX_LOG_CHARS:], encoding="utf-8", errors="replace")
    seconds = round(time.monotonic() - started)
    if result.timed_out:
        return t(
            "{command}: stopped after {minutes} minutes", command=command, minutes=SECONDS // 60
        )
    if result.returncode != 0 and not hosts:
        return t(
            "{command}: failed without network; name the hosts it needs in sandbox.allowed_hosts",
            command=command,
        )
    if result.returncode != 0:
        return t(
            "{command}: failed with code {code}; output in {log}",
            command=command,
            code=result.returncode,
            log=str(log),
        )
    return t("{command}: done in {seconds} s", command=command, seconds=seconds)


def prepare(
    main: Path, copy: Path, log: Path, tell: Callable[[str], None] = lambda _line: None
) -> List[str]:
    """Copy the files and run the setup of a new copy. Failures are told in lines; work goes on."""
    try:
        config = ConfigManager(workspace_path=main).load_config()
    except ConfigError as exc:
        return [t("settings: {problem}", problem=str(exc))]
    setup, patterns = settings(main)
    lines = copy_files(main, copy, patterns, _personal_files(main)) if patterns else []
    if not setup:
        found = proposal(main)
        entry = _entry(main)
        if found and not entry.get("shown"):
            # Shown once: "anka copy setup" asks, and nothing runs before a yes.
            remember(main, shown=True)
            lines.append(
                t(
                    "A setup for copies is proposed: {commands}. Run anka copy setup.",
                    commands="; ".join(found),
                )
            )
        return lines
    for command in setup:
        tell(t("Preparing the copy: {command}", command=command))
        lines.append(_run(copy, command, config, log))
    return lines
