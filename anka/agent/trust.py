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
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from anka.execution.process import GIT
from anka.workspace import config_root

STORE = "trust.json"
# Set by the window for the engine it starts; see follow_from_environment.
WINDOW_ENV = "ANKA_TRUST"
WINDOW_RECORD = "record"
MAX_FILES = 500
MAX_FOLDERS = 2_000
SKIPPED = {".git", "node_modules", ".venv", "venv", "__pycache__"}
MAX_SHOWN_CHARS = 20_000
MAX_NAMED = 12
# Characters that a reader cannot see, but that change what the text says or carry another text.
# Kept: joiners, direction marks and Arabic number signs, which emoji and right-to-left text
# need, and one variation selector, as in many emoji. Several in a row can only hide something.
HIDDEN = re.compile(
    "[\u180e\u200b\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb"
    "\U000e0000-\U000e0fff]|(?<=[\ufe00-\ufe0f])[\ufe00-\ufe0f]"
)
MARK = re.compile(r"<U\+([0-9A-F]{4,6})>")

# Keys are the resolved folder; _decided holds this process's answers (True: the files are used).
_decided: Dict[str, bool] = {}
# Hashes of the files the user said yes to, once this process has looked; None: nobody asks here.
_approved: Optional[Set[str]] = None


def show(text: str) -> str:
    """Return the text with each hidden character as a visible mark such as <U+202E>.

    A byte order mark at the very start is left out of it: many files of Windows have one.
    """
    start = 1 if text.startswith("\ufeff") else 0
    head, rest = text[:start], text[start:]
    return head + HIDDEN.sub(lambda found: _mark(found.group()), rest)


def _mark(char: str) -> str:
    return f"<U+{ord(char):04X}>"


def unshow(text: str, file_text: str) -> str:
    """Put back the hidden characters of a file that show() marked.

    Only those the file has: a mark that the file really holds as text stays one, and nothing
    hidden gets into a file that had nothing hidden.
    """
    if "<U+" not in text:
        return text
    marks = {_mark(char): char for char in set(HIDDEN.findall(file_text))}
    return MARK.sub(
        lambda found: (
            found.group() if found.group() in file_text else marks.get(found.group(), found.group())
        ),
        text,
    )


def _key(root: Path) -> str:
    return str(Path(root).resolve())


def allowed(root: Path) -> bool:
    """Whether the files that steer the agent in this project are used in this process."""
    # After a No, a copy of the project (for a sub-agent, or of /fork) does not use them either.
    return _decided.get(_key(root), all(_decided.values()))


def known(path: Path) -> bool:
    """Whether a file found while working, in a folder below, is one the user said yes to."""
    if _approved is None:
        return True
    try:
        return _digest(path) in _approved
    except OSError:
        return False


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _below(root: Path) -> List[str]:
    """The instruction files in folders of the project, which count for the files next to them."""
    from anka.agent import instructions

    names = (*instructions.INSTRUCTION_FILES, *instructions.OTHER_FILES)
    command = [*GIT, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--"]
    command += [f":(glob)**/{name}" for name in names]
    try:
        done = subprocess.run(command, cwd=root, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []  # What is not named here is not used later either; see known().
    if done.returncode != 0:
        found = []
        for count, (folder, folders, files) in enumerate(os.walk(root)):
            folders[:] = sorted(name for name in folders if name not in SKIPPED)
            found += [os.path.join(folder, name) for name in names if name in files]
            if count >= MAX_FOLDERS:
                break
        return sorted(Path(os.path.relpath(name, root)).as_posix() for name in found)
    return sorted(os.fsdecode(name) for name in done.stdout.split(b"\0") if name)


def _steering(root: Path) -> Dict[str, List[Path]]:
    """What steers the agent, by the name the user sees, and the files it is made of.

    A link is followed like Anka follows it when it reads the file, so its content counts.
    """
    from anka.agent import instructions, skills, specialists

    found: Dict[str, List[Path]] = {}
    pulled: List[Path] = []
    for source in instructions.find(root, True, project=True):
        if source.inside != config_root():
            found[source.name] = [source.path]
            pulled += instructions.includes(source.path, source.inside)
    for name in _below(root):
        path = root / name
        if path.is_file() and instructions.safe_to_send(root, path):
            found.setdefault(name, [path])
            pulled += instructions.includes(path, root)
    for path in pulled:  # Each under its own name, so that the user sees and answers for it.
        found.setdefault(Path(os.path.relpath(path, root)).as_posix(), [path])
    for name in skills.FOLDERS:
        place = root / name
        for folder in sorted(place.iterdir()) if place.is_dir() else []:
            if (folder / "SKILL.md").is_file():  # Its scripts and other files count as well.
                files = sorted(item for item in folder.rglob("*") if item.is_file())
                found[f"{name}/{folder.name}/SKILL.md"] = files[:MAX_FILES]
    for name in (*specialists.FOLDERS, ".anka/commands", ".anka/recipes"):
        place = root / name
        for path in sorted(place.glob("*.md")) if place.is_dir() else []:
            if path.is_file():
                found.setdefault(f"{name}/{path.name}", [path])
    if (root / ".anka.yaml").is_file():
        found[".anka.yaml"] = [root / ".anka.yaml"]
    return found


def fingerprints(root: Path) -> Dict[str, str]:
    """A hash for each of them. One that cannot be read gets a mark that is never approved."""
    prints: Dict[str, str] = {}
    for name, paths in _steering(root).items():
        try:
            if len(paths) == 1:
                prints[name] = _digest(paths[0])
                continue
            whole = hashlib.sha256()
            for path in paths:
                whole.update(f"{path.relative_to(root).as_posix()}\0{_digest(path)}\0".encode())
            prints[name] = whole.hexdigest()
        except OSError:
            continue  # What Anka cannot read cannot steer it.
    return prints


def _load() -> Tuple[Dict[str, Dict[str, str]], float]:
    """The files said yes to, by folder, and when Anka began to ask on this computer."""
    try:
        data = json.loads((config_root() / STORE).read_text(encoding="utf-8"))
        projects = {
            folder: {name: value for name, value in files.items() if isinstance(value, str)}
            for folder, files in data["projects"].items()
            if isinstance(files, dict)
        }
        return projects, float(data["since"])
    except FileNotFoundError:
        return {}, time.time()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, 0.0  # Damaged: ask again, and take no folder as an old one.


def _save(projects: Dict[str, Dict[str, str]], since: float) -> None:
    folder = config_root()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / STORE
    temp = target.with_name(f".{STORE}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"since": since, "projects": projects}, handle, indent=2)
    os.replace(temp, target)


def _record(root: Path, prints: Dict[str, str]) -> None:
    projects, since = _load()
    projects[_key(root)] = prints
    _save(projects, since)


def note_own_change(root: Path, relative: str, before: Optional[bytes]) -> None:
    """Keep the trust in a steering file whose change by Anka the user just said yes to.

    Only when the file was the one the user approved, or is new: a change that came in
    another way, such as a git pull, still has to be asked about.
    """
    if _approved is None or not allowed(root):
        return
    projects, since = _load()
    files = projects.get(_key(root))
    if files is None:
        # A project without a record yet: a file Anka creates is the user's own request.
        files = projects[_key(root)] = {}
    was = None if before is None else hashlib.sha256(before).hexdigest()
    if files.get(relative) != was:
        return
    now = fingerprints(root).get(relative) if _may_steer(relative) else None
    if now is not None:
        files[relative] = now
        _approved.add(now)
        _save(projects, since)


def approve_new(root: Path, relative: str) -> None:
    """Trust a file that Anka wrote for the user, once the user said yes to its text."""
    if not allowed(root):
        return
    projects, since = _load()
    now = fingerprints(root).get(relative)
    if now is None:
        return
    projects.setdefault(_key(root), {})[relative] = now
    if _approved is not None:
        _approved.add(now)
    _save(projects, since)


def _may_steer(relative: str) -> bool:
    """A quick look, so that not every edit reads all these files again."""
    from anka.agent import instructions

    name = relative.rpartition("/")[2]
    return relative.startswith(".") or name in (
        *instructions.INSTRUCTION_FILES,
        *instructions.OTHER_FILES,
    )


def shown(root: Path, names: List[str]) -> List[Tuple[str, str]]:
    """Name and text of these steering files, as the user may read them before answering."""
    out = []
    steering = _steering(root)
    for name in names:
        for path in steering.get(name, []):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            text = data.decode("utf-8", errors="replace")
            if b"\0" in data:
                text = f"[{len(data)} bytes, no text]"
            elif len(text) > MAX_SHOWN_CHARS:
                left = len(text) - MAX_SHOWN_CHARS
                text = f"{text[:MAX_SHOWN_CHARS]}\n[... {left} more characters: {path}]"
            label = name if len(steering[name]) == 1 else path.relative_to(root).as_posix()
            out.append((label, show(text)))
    return out


def earlier_conversations(root: Path, since: float) -> bool:
    """Whether a conversation was made in this folder before Anka began to ask."""
    from anka.conversation.session import SessionManager

    try:
        sessions = SessionManager().list_sessions(limit=200)
    except (OSError, ValueError, RuntimeError):
        return False
    # The clock of Windows stands still for 15 ms, and a conversation's time is rounded: at the
    # same moment it is not an earlier one, so the question is asked.
    since -= 1e-5
    return any(
        session.workspace == _key(root) and _seconds(session.created_at) < since
        for session in sessions
    )


def _seconds(text: str) -> float:
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return float("inf")


def status(root: Path) -> str:
    """ "on" or "off" when the folder has such files, else nothing."""
    if not _steering(root):
        return ""
    return "on" if allowed(root) else "off"


def _at_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _plain(text: str) -> str:
    """Names and texts of a stranger must not drive the terminal."""
    return "".join(
        char if char.isprintable() or char in "\t\n" else "\ufffd" for char in show(text)
    )


def ask_at_console(
    root: Path,
    t: Callable[..., str],
    earlier: Callable[[Path, float], bool] = earlier_conversations,
    main: Optional[Path] = None,
) -> None:
    """Ask once, in the terminal, before the console opens. Nothing is asked without a terminal.

    ``main`` is the folder that a worktree was made from: what was approved there counts here.
    """
    global _approved
    if not _at_terminal() or _key(root) in _decided:
        return
    if main is not None and not _decided.get(_key(main), True):
        _decided[_key(root)] = False  # The copy of a project whose files were declined just now.
        return
    current, _, fresh, changed, since, _ = _look(root, main, earlier)
    if not (config_root() / STORE).exists():
        _save({}, since)  # From now on a conversation alone is no sign of trust.
    yes = not fresh or _asked(root, t, fresh, changed=changed)
    _decided[_key(root)] = yes
    _approved = (_approved or set()) | (set(current.values()) if yes else set())
    if yes and current != _load()[0].get(_key(root), {}):
        # What was there when the question was asked, not what may have come in since.
        _record(root, current)


def _look(
    root: Path, main: Optional[Path], earlier: Callable[[Path, float], bool]
) -> Tuple[Dict[str, str], Dict[str, str], List[str], bool, float, bool]:
    """The steering files now, the ones said yes to, the new or changed names, and whether any
    was approved before. ``auto`` is set when an old folder is taken as seen, without a question.
    """
    current = fingerprints(root)
    projects, since = _load()
    files = projects.get(_key(root), {})
    approved = {**projects.get(_key(main), {}), **files} if main is not None else files
    auto = False
    if current and not approved and earlier(main or root, since):
        approved, auto = current, True
    fresh = [name for name in sorted(current) if approved.get(name) != current[name]]
    return current, files, fresh, bool(approved), since, auto


def question(
    root: Path,
    main: Optional[Path] = None,
    earlier: Callable[[Path, float], bool] = earlier_conversations,
    again: bool = False,
) -> Optional[Dict[str, Any]]:
    """What the user must answer before this project's own files count, or None when nothing is.

    The names are the steering files that are new or changed; ``seen`` is what was there, to pass
    to answer(). Writes nothing. A folder with conversations from before the question existed is
    not asked (see adopt). A "no" is kept for the process; with ``again``, a "yes" is not, so a
    change made since is asked about again (the window asks before each new job).
    """
    decided = _decided.get(_key(root))
    if decided is False or (decided is True and not again):
        return None
    current, _, fresh, changed, _, _ = _look(root, main, earlier)
    if not fresh:
        return None
    return {"names": fresh, "changed": changed, "seen": current}


def answer(root: Path, yes: bool, seen: Dict[str, str]) -> None:
    """Keep the answer to a question: ``seen`` is what it showed, not what came in since."""
    global _approved
    _decided[_key(root)] = yes
    _approved = (_approved or set()) | (set(seen.values()) if yes else set())
    if yes:
        _record(root, seen)


def adopt(root: Path, earlier: Callable[[Path, float], bool] = earlier_conversations) -> None:
    """A folder with conversations from before the question existed is taken as seen, as the
    console does; nothing is asked. Writes only then."""
    if _key(root) in _decided:
        return
    current, _, _, _, since, auto = _look(root, None, earlier)
    if auto:
        if not (config_root() / STORE).exists():
            _save({}, since)
        _record(root, current)


def declined(root: Path) -> bool:
    """Whether the user said no to this project's files in this process."""
    return _decided.get(_key(root)) is False


def follow_from_environment(root: Path) -> None:
    """In the engine that the window starts: take its word for trust, and take the word away.

    The variable is removed from the environment, so no command that the model runs sees it.
    Without the variable nothing changes.
    """
    if os.environ.pop(WINDOW_ENV, "") == WINDOW_RECORD:
        follow_record(root)


def follow_record(root: Path) -> None:
    """For a process with no terminal that the window started: the project's own files count
    only if each of them is as the user last said yes to, and nothing else changed. Otherwise,
    and when anything goes wrong, they do not count in this process. Writes nothing, asks nothing.
    """
    global _approved
    key = _key(root)
    try:
        current = fingerprints(root)
        record = _load()[0].get(key)
        # Only the files there now are compared: one the user deleted does not take the rest
        # out. Every one that is there must be as the user said yes to, and nothing new.
        known = dict(record or {})
        matched = all(known.get(name) == fingerprint for name, fingerprint in current.items())
    except Exception:  # Fail safe: whatever went wrong, the files stay out.
        matched = False
        current = {}
    _decided[key] = matched
    _approved = set(current.values()) if matched else set()


def _asked(root: Path, t: Callable[..., str], names: List[str], changed: bool) -> bool:
    listed = ", ".join(_plain(name).replace("\n", " ") for name in names[:MAX_NAMED])
    if len(names) > MAX_NAMED:
        listed += f", … +{len(names) - MAX_NAMED}"
    question = (
        t("This project changed its instructions for Anka: {list}. Use them?", list=listed)
        if changed
        else t("This project brings its own instructions for Anka: {list}. Use them?", list=listed)
    )
    while True:
        print(question)
        print(f"  1. {t('Yes')}\n  2. {t('No, not for now')}\n  3. {t('Show them')}")
        try:
            choice = input(f"{t('Choose 1, 2 or 3')}: ").strip()
        except EOFError:
            choice = ""
        if choice == "3":
            for name, text in shown(root, names):
                print(f"\n--- {_plain(name)}\n{_plain(text)}")
            print()
        elif choice == "1":
            return True
        elif choice in ("2", ""):
            print(t("Anka does not use this project's files in this session; it asks again later."))
            return False
