# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Trust in a project's own steering files: instructions, skills, agents, commands, settings.

A project someone else wrote can steer the agent, so the console asks once before it uses them.
The answer is kept per folder with a hash of those files, in the user's own data folder. Where
nobody can answer (pipes, CI, the desktop, ACP) nothing is asked and nothing changes.
Text that comes from outside is also shown without hidden characters, so no reader sees one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from anka.workspace import config_root, stays_inside

STORE = "trust.json"
MAX_FILES = 500
MAX_SHOWN_CHARS = 4_000
# Characters that a reader cannot see, but that change what the text says. Zero-width joiners,
# the direction marks and the Arabic number signs are kept: emoji and right-to-left text need them.
KEPT = {
    0x00AD,
    0x061C,
    0x200C,
    0x200D,
    0x200E,
    0x200F,
    0x06DD,
    0x070F,
    0x08E2,
    *range(0x0600, 0x0606),
}
MARK = re.compile(r"<U\+([0-9A-F]{4,6})>")

# Keys are the resolved folder; _decided holds this process's answers (True: the files are used).
_decided: Dict[str, bool] = {}


def hidden(char: str) -> bool:
    """Whether a character is invisible and can change how text reads."""
    code = ord(char)
    if 0xE0000 <= code <= 0xE007F or 0x202A <= code <= 0x202E or 0x2066 <= code <= 0x2069:
        return True
    if code in (0x200B, 0x2060, 0xFEFF):
        return True
    return unicodedata.category(char) == "Cf" and code not in KEPT


def show(text: str) -> str:
    """Return the text with each hidden character as a visible mark such as <U+202E>.

    A byte order mark at the very start is left out of it: many files of Windows have one.
    """
    start = 1 if text.startswith("\ufeff") else 0
    head, rest = text[:start], text[start:]
    if not any(hidden(char) for char in rest):
        return text
    return head + "".join(f"<U+{ord(c):04X}>" if hidden(c) else c for c in rest)


def unshow(text: str) -> str:
    """Put back the hidden characters that show() marked, so an edit finds the real text."""

    def back(match: "re.Match[str]") -> str:
        code = int(match.group(1), 16)
        return chr(code) if code <= 0x10FFFF and hidden(chr(code)) else match.group(0)

    return MARK.sub(back, text)


def real(file_text: str, given: str) -> str:
    """The text an edit should look for: as given, or with the marks of show() taken back."""
    if not given or given in file_text:
        return given
    return unshow(given)


def _key(root: Path) -> str:
    return str(Path(root).resolve())


def allowed(root: Path) -> bool:
    """Whether the files that steer the agent in this project are used in this process."""
    return _decided.get(_key(root), True)


def word(root: Path) -> str:
    """One word for the status: whether the project's own files are used."""
    return "on" if allowed(root) else "off"


def _steering(root: Path) -> Dict[str, Path]:
    """Every file of the project that steers the agent, by its name as the user sees it."""
    from anka.agent import instructions, skills, specialists

    found: Dict[str, Path] = {}

    def add(path: Path, name: str, inside: Path = root) -> None:
        if len(found) >= MAX_FILES or not path.is_file() or not stays_inside(inside, path):
            return
        found.setdefault(name, path)

    for source in instructions.find(root, True, project=True):
        if source.inside != config_root():
            add(source.path, source.name, source.inside)
    for name in skills.FOLDERS:
        place = root / name
        for folder in sorted(place.iterdir()) if place.is_dir() else []:
            add(folder / "SKILL.md", f"{name}/{folder.name}/SKILL.md")
    for name in specialists.FOLDERS:
        place = root / name
        for path in sorted(place.glob("*.md")) if place.is_dir() else []:
            add(path, f"{name}/{path.name}")
    for path in sorted((root / ".anka" / "commands").glob("*.md")):
        add(path, f".anka/commands/{path.name}")
    add(root / ".anka.yaml", ".anka.yaml")
    return found


def fingerprints(root: Path) -> Dict[str, str]:
    """A hash for each steering file that can be read; links out of the project do not count."""
    prints: Dict[str, str] = {}
    for name, path in _steering(root).items():
        try:
            prints[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    return prints


def _load() -> Dict[str, Dict[str, object]]:
    try:
        data = json.loads((config_root() / STORE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}  # Unreadable: ask again, which is the safe answer.
    projects = data.get("projects") if isinstance(data, dict) else None
    return projects if isinstance(projects, dict) else {}


def _save(projects: Dict[str, object]) -> None:
    folder = config_root()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / STORE
    temp = target.with_name(f".{STORE}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(temp, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"projects": projects}, handle, indent=2)
    os.replace(temp, target)


class Question:
    """What the console asks: the files that are new or changed, and whether any were known."""

    def __init__(self, names: List[str], changed: bool) -> None:
        self.names = names
        self.changed = changed


def plan(root: Path, earlier: Callable[[], bool] = lambda: False) -> Optional[Question]:
    """Return the question to ask, or None when nothing new needs an answer.

    A folder that has earlier conversations, and no record yet, counts as trusted once.
    """
    current = fingerprints(root)
    if not current:
        return None
    projects = _load()
    record = projects.get(_key(root))
    if not isinstance(record, dict):
        if earlier():
            _record(root, current)
            return None
        return Question(sorted(current), changed=False)
    known = record.get("files") if isinstance(record.get("files"), dict) else {}
    fresh = [name for name in sorted(current) if known.get(name) != current[name]]
    if not fresh:
        return None
    return Question(fresh, changed=bool(known))


def _record(root: Path, prints: Dict[str, str]) -> None:
    projects = _load()
    projects[_key(root)] = {"files": prints}
    _save(projects)


def answer(root: Path, yes: bool) -> None:
    """Keep the user's answer for this process; a yes is also kept for the next start."""
    _decided[_key(root)] = yes
    if yes:
        _record(root, fingerprints(root))


def note_own_change(root: Path, relative: str, before: Optional[bytes]) -> None:
    """Keep the trust in a steering file that Anka itself changed, after the user's yes.

    Only when the file was the one the user approved (or Anka made it): a change that came
    in another way, such as a git pull, still has to be asked about.
    """
    if not allowed(root):
        return
    projects = _load()
    record = projects.get(_key(root))
    if not isinstance(record, dict) or not isinstance(record.get("files"), dict):
        return
    files = dict(record["files"])
    known = files.get(relative)
    was = None if before is None else hashlib.sha256(before).hexdigest()
    # Known and not the file the user approved, or new to the record and not made by Anka.
    if (known is not None and known != was) or (known is None and before is not None):
        return
    current = fingerprints(root)
    if relative in current:
        files[relative] = current[relative]
        projects[_key(root)] = {"files": files}
        _save(projects)


def shown(root: Path) -> List[Tuple[str, str]]:
    """Name and text of each steering file, as the user may read them before answering."""
    out = []
    for name, path in _steering(root).items():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out.append((name, show(text)[:MAX_SHOWN_CHARS]))
    return out


def earlier_conversations(root: Path) -> bool:
    """Whether a conversation was made in this folder before this feature asked anything."""
    from anka.conversation.session import SessionManager

    try:
        sessions = SessionManager().list_sessions(limit=50)
    except (OSError, ValueError, RuntimeError):
        return False
    return any(session.workspace == _key(root) for session in sessions)


def status(root: Path) -> str:
    """ "on" or "off" when the folder has such files, else nothing."""
    if not fingerprints(root):
        return ""
    return word(root)


def _at_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask_at_console(root: Path, t: Callable[..., str], earlier: Callable[[], bool]) -> None:
    """Ask once, in the terminal, before the console opens. Nothing is asked without a terminal."""
    if not _at_terminal():
        return
    question = plan(root, earlier)
    if question is None:
        return
    while True:
        lead = (
            t("This project changed its instructions for Anka: {list}. Use them?")
            if question.changed
            else t("This project brings its own instructions for Anka: {list}. Use them?")
        )
        print(lead.format(list=", ".join(question.names)))
        print(f"  1. {t('Yes')}\n  2. {t('No, not for now')}\n  3. {t('Show them')}")
        try:
            choice = input(f"{t('Choose 1, 2 or 3')}: ").strip()
        except EOFError:
            choice = ""
        if choice == "3":
            for name, text in shown(root):
                print(f"\n--- {name}\n{text}")
            continue
        if choice == "1":
            answer(root, True)
        else:
            answer(root, False)
            print(t("Anka does not use this project's files in this session; it asks again later."))
        return
