# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/skill new and /skill remove: skills written from work or words, and moved to the trash."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from rich.text import Text

from anka.agent import skill_install, skill_writer, trust
from anka.agent.skills import FOLDERS, find_skills
from anka.cli import mcp_console
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable
from anka.workspace import config_root

SERVER_FILE = "server.json"
MAX_SERVER_BYTES = 20_000
RETRY = "The skill is not usable yet:\n{problems}\nWrite the whole SKILL.md again, corrected."
TRASH = "trash"


async def command(shell: Any, argument: str) -> None:
    action, _sep, rest = argument.strip().partition(" ")
    if action.lower() == "new":
        await _new(shell, rest.strip())
    elif action.lower() == "remove":
        await _remove(shell, rest.strip())
    elif action.lower() == "add":
        folder = rest.strip()
        # "--project" keeps the skill in the project folder, where Git shares it with the team.
        project = folder.endswith(" --project") or folder == "--project"
        await _add(shell, folder.removesuffix("--project").strip(), project)
    elif action.lower() == "server":
        await _server(shell, rest.strip())
    else:
        raise RuntimeError(
            t("Say /skill new [words], /skill add FOLDER, /skill server NAME or /skill remove NAME")
        )


async def _server(shell: Any, name: str) -> None:
    """Add the server that a skill brings, through /mcp add: its program is shown, and a yes is asked."""
    skill = find_skills(shell.root_path).get(name.lower()) if name else None
    if skill is None:
        raise RuntimeError(t("Unknown skill: {name}", name=name or "?"))
    path = skill.folder / SERVER_FILE
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(t("This skill brings no server"))
    if path.stat().st_size > MAX_SERVER_BYTES:
        raise RuntimeError(t("The server file of this skill is too large"))
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", skill.name):
        raise RuntimeError(t("A name is lowercase letters, digits and dashes: use --as NAME."))
    text = path.read_text(encoding="utf-8")
    try:
        json.loads(text)
    except ValueError as exc:
        raise RuntimeError(t("This JSON cannot be read.")) from exc
    await mcp_console._add(shell, text, skill.name)


async def _add(shell: Any, folder: str, project: bool = False) -> None:
    """One skill from a folder: its name and size are shown, and nothing is copied before a yes."""
    if not folder:
        raise RuntimeError(t("Say /skill add FOLDER, the folder that holds the SKILL.md"))
    skills_root = shell.root_path / FOLDERS[0] if project else config_root() / "skills"
    existing = find_skills(shell.root_path).keys()
    try:
        proposal = skill_install.prepare(Path(folder).expanduser(), skills_root, existing)
    except skill_install.InstallError as exc:
        raise RuntimeError(t(exc.template, **exc.values)) from exc
    question = t(
        "Add the skill {name} ({count} files) to {folder}? {description}",
        name=proposal.name,
        count=len(proposal.files),
        folder=printable(str(skills_root)),
        description=printable(proposal.description),
    )
    if not await shell._yes(question):
        return
    try:
        target = await asyncio.to_thread(skill_install.install, proposal)
    except skill_install.InstallError as exc:
        raise RuntimeError(t(exc.template, **exc.values)) from exc
    if project:
        # The project's skills count once the project is trusted; the yes above is the trust here.
        trust.approve_new(shell.root_path, f"{FOLDERS[0]}/{proposal.name}/SKILL.md")
    shell.console.print(
        Text.assemble(("✓ ", LOOK.good), t("Added the skill: {path}", path=printable(str(target))))
    )


def suggest(shell: Any, report: Any) -> None:
    """One quiet line after a request that took a few tries: at most once a day."""
    if report.status != "done" or not shell.cfg.suggest_skills or shell.agent.private is not None:
        return
    if skill_writer.failed_commands(shell.agent.messages) < 3:
        return
    mark = config_root() / "skill-suggested"
    today = time.strftime("%Y-%m-%d")
    try:
        if mark.exists() and mark.read_text(encoding="utf-8") == today:
            return
        mark.write_text(today, encoding="utf-8")
    except OSError:
        return  # Without the mark it would come after every request.
    line = t("This took a few tries. Keep what worked as a skill? /skill new")
    shell.console.print(Text(line, LOOK.muted))


async def _new(shell: Any, words: str) -> None:
    requests, commands, files = skill_writer.facts(shell.agent.messages)
    if not words and not requests:
        raise RuntimeError(t("Nothing to write a skill from yet: give the words after /skill new"))
    ask = make_ask(shell.gateway, shell._model_name())
    prompt = skill_writer.request(words, requests, commands, files)
    home = Path.home()
    taken = set(find_skills(shell.root_path))
    with shell._beside(t("Writing a skill")):
        text, cost = await ask(skill_writer.SYSTEM, prompt)
        shell._count(0, cost)
        problems = skill_writer.check(text, commands, taken, home)
        if problems:
            wrong = "\n".join(f"- {problem}" for problem in problems)
            text, cost = await ask(skill_writer.SYSTEM, f"{prompt}\n\n{t(RETRY, problems=wrong)}")
            shell._count(0, cost)
            problems = skill_writer.check(text, commands, taken, home)
    if problems:
        for problem in problems:
            shell.console.print(Text(f"! {printable(problem)}", style=LOOK.warn))
        raise RuntimeError(t("The skill was not written: its text did not pass the checks."))
    shell.console.print(Text(printable(text), LOOK.muted))
    options = [
        Option("me", t("For me")),
        Option("project", t("For this project")),
        Option("no", t("No, do not keep it")),
    ]
    choice = await shell.screen.choose_async(t("Keep this skill?"), options, "no")
    if choice not in ("me", "project"):
        return
    name = skill_writer.skill_name(text)
    path = _target(shell.root_path, choice, name)
    if path.exists():
        raise RuntimeError(t("A skill named {name} exists already", name=name))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(text if text.endswith("\n") else f"{text}\n")
    if choice == "project":
        trust.approve_new(shell.root_path, f"{FOLDERS[0]}/{name}/SKILL.md")
    shell.console.print(
        Text.assemble(("✓ ", LOOK.good), t("Skill {name} is kept at {path}", name=name, path=path))
    )


def _target(root: Path, scope: str, name: str) -> Path:
    base = root / FOLDERS[0] if scope == "project" else config_root() / "skills"
    return base / name / "SKILL.md"


async def _remove(shell: Any, name: str) -> None:
    skills = find_skills(shell.root_path)
    skill = skills.get(name.lower())
    if not name or skill is None:
        raise RuntimeError(t("Unknown skill: {name}", name=name or "?"))
    if ":" in skill.name:
        raise RuntimeError(t("A skill of a plugin is removed with the plugin."))
    question = t(
        "Move the skill {name} ({folder}) to the trash? It can be put back from the trash folder.",
        name=skill.name,
        folder=printable(str(skill.folder)),
    )
    if not await shell._yes(question):
        return
    target = await asyncio.to_thread(_to_trash, skill.folder, skill.name)
    shell.console.print(
        Text.assemble(("✓ ", LOOK.good), t("Moved to the trash: {path}", path=target))
    )


def _to_trash(folder: Path, name: str) -> Path:
    trash = config_root() / TRASH / "skills"
    trash.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = trash / f"{name}-{stamp}"
    number = 2
    while target.exists():  # Two removals in one second keep both.
        target = trash / f"{name}-{stamp}-{number}"
        number += 1
    shutil.move(str(folder), str(target))
    return target
