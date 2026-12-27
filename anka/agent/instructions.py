# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Instruction files: which there are, when each applies, and how much of them is read.

Besides AGENTS.md, the rule files that other coding tools keep in a project are read, each
as its own documentation describes it. All of it is text of the project: it has to stay
inside it, has limits, and whatever is in it never keeps Anka from starting.
"""

from __future__ import annotations

import fnmatch
import itertools
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from anka.agent import trust
from anka.conversation.tools import SENSITIVE_NAMES
from anka.private_files import is_private, patterns_for
from anka.workspace import config_root, stays_inside

INSTRUCTION_FILES = ("AGENTS.md", "ANKA.md", "CLAUDE.md")
# Of Gemini CLI. Like the ones above, it also counts in the folders above and below.
OTHER_FILES = ("GEMINI.md",)
MAX_INSTRUCTION_CHARS = 20_000
# Of all files of one conversation together; whoever pays for the model did not write them.
MAX_TOTAL_CHARS = 60_000
# Less room than this is not worth a part of a file.
MIN_PART_CHARS = 1_000
MAX_PARENTS = 12
MAX_DEPTH = 12
MAX_RULES = 40
MAX_LISTED = 2_000
MAX_PATTERNS = 20
MAX_PATTERN_CHARS = 200
MAX_HEAD_LINES = 40
SHORTENED = "\n[... shortened ...]\n"
# A line that is only "@path" pulls that file in: at most these, this deep, this long each.
MAX_PULLED_FILES = 5
MAX_PULL_LEVELS = 3
MAX_PULLED_CHARS = 20_000

Fields = Dict[str, Union[str, List[str]]]
# The patterns of a rule; none means from the start, and None that it is not read by itself.
When = Optional[Tuple[str, ...]]


@dataclass(frozen=True)
class Source:
    """One instruction file, and when it applies."""

    path: Path
    # As the model and the user see it.
    name: str
    # The folder it must not lead out of.
    inside: Path
    # Given with the first file that fits one of them. Empty: given from the start.
    patterns: Tuple[str, ...] = ()
    # Its text begins with lines about when it applies.
    with_head: bool = False
    # The lower, the less it may fall to the limit of all files together.
    rank: int = 0

    def fits(self, relative: str) -> bool:
        return any(matches(pattern, relative) for pattern in self.patterns)


def safe_to_send(root_path: Path, path: Path, private: Optional[Sequence[str]] = None) -> bool:
    """Whether a text of the project is its own, and no link to a secret or a private file."""
    if not stays_inside(root_path, path) or SENSITIVE_NAMES.search(path.resolve().name):
        return False
    globs = patterns_for(root_path) if private is None else private
    try:
        relative = path.resolve().relative_to(root_path.resolve()).as_posix()
    except ValueError:
        return False
    return not is_private(relative, globs)


def repository_root(root_path: Path) -> Optional[Path]:
    """The folder that holds the repository the project is part of, if it is close enough.

    Only a ".git" that the user owns counts: a stranger's ".git" in a shared folder would
    otherwise make that folder's instruction files this project's own.
    """
    for folder in [root_path, *root_path.parents][: MAX_PARENTS + 1]:
        marker = folder / ".git"
        if os.path.lexists(marker):
            if _owned(marker):
                return folder
            return None
    return None


def _owned(path: Path) -> bool:
    """Whether a file or folder is not a link and belongs to the user who runs Anka."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    if os.path.islink(path):
        return False
    if not hasattr(os, "getuid"):  # Windows: no owners to compare; the folder is not a link.
        return True
    return status.st_uid == os.getuid()


def own_file(folder: Path, inside: Path, others: bool = False) -> Optional[Path]:
    """The instruction file of a folder. Only the first: projects keep copies for other tools."""
    for name in (*INSTRUCTION_FILES, *(OTHER_FILES if others else ())):
        path = folder / name
        if path.is_file() and safe_to_send(inside, path):
            return path
    return None


def find(
    root_path: Path, others: bool = True, origin: Optional[Path] = None, project: bool = True
) -> List[Source]:
    """Return the instruction files of a project, the general ones first.

    A copy of a project has the folders above its origin. Without ``project`` (the user has not
    said yes to the project's files) only the user's own file is returned.
    """
    place = origin or root_path
    found: List[Source] = []
    personal = config_root() / INSTRUCTION_FILES[0]
    if personal.is_file():
        found.append(Source(personal, personal.name, personal.parent))
    if not project:
        return found
    top = repository_root(place)
    above = (
        []
        if top in {None, place}
        else [top, *(item for item in place.parents if top in item.parents)]
    )
    for folder in sorted(above, key=lambda item: len(item.parts)):
        path = own_file(folder, top or folder, others)
        if path is not None:
            name = Path(os.path.relpath(path, place)).as_posix()
            distance = len(place.parts) - len(folder.parts)
            found.append(Source(path, name, top or folder, rank=1 + distance))
    path = own_file(root_path, root_path, others)
    if path is not None:
        found.append(Source(path, path.name, root_path, rank=1))
    return found + (rule_files(root_path) if others else [])


def rule_files(root_path: Path) -> List[Source]:
    """Return what other tools read in this project, and that Anka can apply the same way."""
    found: List[Source] = []

    def add(path: Path, when: Optional[Callable[[Optional[Fields]], When]] = None) -> None:
        if not path.is_file() or not safe_to_send(root_path, path):
            return
        name = path.relative_to(root_path).as_posix()
        if when is None:
            found.append(Source(path, name, root_path, rank=MAX_PARENTS + 2))
            return
        try:
            fields, _body = split_head(read_text(path, MAX_HEAD_LINES * MAX_PATTERN_CHARS)[0])
            patterns = when(fields)
        except (OSError, ValueError):
            return
        if patterns is not None:
            found.append(Source(path, name, root_path, patterns, True, MAX_PARENTS + 2))

    def folder(name: str, pattern: str, when: Callable[[Optional[Fields]], When]) -> None:
        place = root_path / name
        try:
            listing = place.rglob(pattern) if "**" in pattern else place.glob(pattern)
            paths = sorted(itertools.islice(listing, MAX_LISTED))  # Not a folder without end.
        except OSError:
            return
        for path in paths[:MAX_RULES]:
            add(path, when)

    add(root_path / ".cursorrules")
    folder(".cursor/rules", "**/*.mdc", _cursor)
    add(root_path / ".github" / "copilot-instructions.md")
    folder(".github/instructions", "**/*.instructions.md", _copilot)
    folder(".kiro/steering", "*.md", _kiro)
    add(root_path / ".windsurfrules")
    folder(".windsurf/rules", "*.md", _windsurf)
    add(root_path / ".clinerules")
    folder(".clinerules", "*.md", _cline)
    # The team's rules, once the user accepted them (anka/company/shared.py); read like any other.
    from anka.company import shared

    for path in shared.rule_paths()[:MAX_RULES]:
        found.append(Source(path, f"shared rule {path.name}", path.parent, rank=MAX_PARENTS + 2))
    return found


def _cursor(fields: Optional[Fields]) -> When:
    if fields is None:  # Without the lines at the top, Cursor only takes it on request.
        return None
    if str(fields.get("alwaysApply", "")).lower() == "true":
        return ()
    # With a description alone, Cursor lets the model decide; Anka then leaves it out.
    return patterns_of(fields.get("globs")) or None


def _copilot(fields: Optional[Fields]) -> When:
    return patterns_of((fields or {}).get("applyTo")) or None


def _kiro(fields: Optional[Fields]) -> When:
    mode = (fields or {}).get("inclusion", "always")
    if mode == "always":
        return ()
    if mode == "fileMatch":
        return patterns_of((fields or {}).get("fileMatchPattern")) or None
    return None  # "manual" is for the user to name, "auto" for Kiro to judge.


def _windsurf(fields: Optional[Fields]) -> When:
    trigger = (fields or {}).get("trigger")  # Its documentation does not say what none means.
    if trigger == "always_on":
        return ()
    return (patterns_of((fields or {}).get("globs")) or None) if trigger == "glob" else None


def _cline(fields: Optional[Fields]) -> When:
    if fields is None or "paths" not in fields:
        return ()
    return patterns_of(fields["paths"]) or None  # An empty list means never.


def patterns_of(value: Union[str, List[str], None]) -> Tuple[str, ...]:
    """Read file patterns, written as a list or with commas between them."""
    found: List[str] = []
    for item in [value] if isinstance(value, str) else (value or []):
        found += _commas(item)
    # Control characters would reach the terminal through /status, so such a pattern is dropped.
    return tuple(
        one for one in found if one and len(one) <= MAX_PATTERN_CHARS and one.isprintable()
    )[:MAX_PATTERNS]


def _commas(text: str) -> List[str]:
    """Split at commas, except those inside {a,b}, and strip quotes and spaces around each part."""
    found: List[str] = []
    depth, start = 0, 0
    for index, char in enumerate(f"{text},"):
        depth += (char == "{") - (char == "}")
        if char == "," and depth <= 0:  # A comma in {a,b} is part of the pattern.
            found.append(text[start:index].strip().strip("\"'").strip())
            start = index + 1
    return found


def split_head(text: str) -> Tuple[Optional[Fields], str]:
    """Separate the lines at the top that say when a rule applies from the rule.

    Only "name: value" and lists are understood, which is all these files need; a YAML
    parser would refuse what Cursor writes ("globs: *.py") and can be made to work very long.
    Raises ValueError when the lines have no end.
    """
    lines = text.lstrip("\ufeff").split("\n")
    if lines[0].strip() != "---":
        return None, text
    end = next(
        (
            index
            for index, line in enumerate(lines[1 : MAX_HEAD_LINES + 2], 1)
            if line.strip() == "---"
        ),
        0,
    )
    if not end:
        raise ValueError("the lines at the top have no end")
    fields: Fields = {}
    name = ""
    for line in lines[1:end]:
        stripped = line.strip()
        item = stripped[1:].strip().strip("\"'") if stripped.startswith("-") else None
        if item is not None and name and isinstance(fields.get(name), list):
            fields[name].append(item)  # type: ignore[union-attr]
            continue
        name, colon, value = line.partition(":")
        name, value = name.strip(), value.strip()
        if not colon or not name or line[:1] in " \t#":
            name = ""
            continue
        if value.startswith("[") and value.endswith("]"):
            fields[name] = list(_commas(value[1:-1]))
        elif value:
            fields[name] = value.strip("\"'")
        else:
            fields[name] = []
    return fields, "\n".join(lines[end + 1 :])


def matches(pattern: str, relative: str) -> bool:
    """Whether a path of the project fits a pattern: * stays in one folder, ** crosses them."""
    choices = _alternatives(pattern)
    path = PurePosixPath(relative).parts
    return any(_fits(choice, path) for choice in choices)


def _alternatives(pattern: str) -> List[Tuple[str, ...]]:
    """Write {a,b} out, and cut each pattern into its folders."""
    todo, done = [pattern.strip()], []
    while todo and len(todo) + len(done) <= MAX_PATTERNS:
        item = todo.pop()
        start, end = item.find("{"), item.find("}")
        if 0 <= start < end and "{" not in item[start + 1 : end]:
            todo += [
                item[:start] + part + item[end + 1 :] for part in item[start + 1 : end].split(",")
            ]
            continue
        if item.endswith("/"):  # A folder stands for all that is in it.
            item += "**"
        done.append(tuple(part for part in item.split("/") if part not in {"", "."}))
    return [] if todo else done


def _fits(parts: Sequence[str], path: Sequence[str]) -> bool:
    """Go through the path once, with every place of the pattern it may have reached."""

    def reach(places: set) -> set:
        for place in sorted(places):
            while place < len(parts) and parts[place] == "**":
                place += 1
                places.add(place)
        return places

    places = reach({0})
    for part in path:
        after = set()
        for place in places:
            if place < len(parts) and parts[place] == "**":
                after.add(place)
            elif place < len(parts) and fnmatch.fnmatchcase(part, parts[place]):
                after.add(place + 1)
        places = reach(after)
    return bool(parts) and len(parts) in places


def read_text(path: Path, limit: int = MAX_INSTRUCTION_CHARS) -> Tuple[str, bool]:
    """Return what a file says, within the limit, and whether a part is missing.

    Raises OSError or ValueError for what cannot be read as text. Of a very large file,
    only the two ends are read at all.
    """
    most = limit * 4  # A character takes up to four bytes.
    with open(path, "rb") as handle:
        whole = os.fstat(handle.fileno()).st_size <= most + most // 2
        head, tail = handle.read(most + most // 2 if whole else most), b""
        if not whole:
            handle.seek(-(most // 2), os.SEEK_END)
            # The first character may have been cut in two.
            tail = handle.read(most // 2).lstrip(bytes(range(0x80, 0xC0)))
    if b"\0" in head or b"\0" in tail:
        raise ValueError("not a text")
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError as exc:
        if whole or exc.start < len(head) - 4:
            raise
        text = head[: exc.start].decode("utf-8")  # And so may the last one.
    text = text.lstrip("\ufeff")
    if tail:
        text += SHORTENED + tail.decode("utf-8")
    text = text.strip()
    if len(text) > limit:  # Notes are at the end.
        half = (limit - len(SHORTENED)) // 2
        return f"{text[:half]}{SHORTENED}{text[-half:]}", True
    return text, bool(tail)


def pull(
    text: str,
    path: Path,
    inside: Path,
    given: Iterable[Path] = (),
    may: Callable[[Path], bool] = lambda _path: True,
) -> Tuple[str, List[Path]]:
    """Put in the files that lines "@path" of an instruction file name; return text and files.

    A path is relative to the file that names it, and must stay inside ``inside``. The line
    stays as it is for a file that cannot be used, that the model has already (``given``),
    or that ``may`` refuses.
    """
    used: List[Path] = []
    seen = {path.resolve(), *(item.resolve() for item in given)}

    def allowed(found: Optional[Path]) -> Optional[Path]:
        return found if found is not None and may(found) else None

    return _pull(text, path, inside, 0, seen, used, allowed), used


def _pull(
    text: str,
    base: Path,
    inside: Path,
    level: int,
    seen: set,
    used: List[Path],
    allowed: Callable[[Optional[Path]], Optional[Path]],
) -> str:
    lines = []
    fence = ""
    for line in text.split("\n"):
        mark = line.strip()[:3]
        if mark in ("```", "~~~") and fence in ("", mark):
            fence = "" if fence else mark
        target = line.strip()[1:] if line.strip().startswith("@") and not fence else ""
        found = None
        if target and level < MAX_PULL_LEVELS:
            found = allowed(_named(target, base, inside, seen, used))
        if found is None:
            lines.append(line)
            continue
        shown = found.resolve().relative_to(inside.resolve()).as_posix()
        body = _pull(_read(found), found, inside, level + 1, seen, used, allowed)
        lines.append(f"[Pulled in from {shown}]\n{body}\n[End of {shown}]")
    return "\n".join(lines)


def _named(target: str, base: Path, inside: Path, seen: set, used: List[Path]) -> Optional[Path]:
    """The file a line names, if it may be pulled in and has not been yet."""
    if target.startswith(("~", "/", "\\")) or Path(target).is_absolute() or "://" in target:
        return None
    if len(used) >= MAX_PULLED_FILES:
        return None
    candidate = base.parent / target
    if not candidate.is_file() or not safe_to_send(inside, candidate):
        return None
    if candidate.resolve() in seen:
        return None
    try:
        read_text(candidate, MAX_PULLED_CHARS)
    except (OSError, ValueError):
        return None
    seen.add(candidate.resolve())
    used.append(candidate)
    return candidate


def _read(path: Path) -> str:
    try:
        return read_text(path, MAX_PULLED_CHARS)[0]
    except (OSError, ValueError):
        return ""


def includes(path: Path, inside: Path) -> List[Path]:
    """The files that an instruction file pulls in, so that a change to them is asked about."""
    try:
        text, _shortened = read_text(path)
    except (OSError, ValueError):
        return []
    return pull(text, path, inside)[1]


class Instructions:
    """The instructions of one conversation: what there is, and what the model has got."""

    def __init__(self, root_path: Path, others: bool = True, origin: Optional[Path] = None) -> None:
        self.root_path = root_path
        self.others = others
        # Later instructions come with tool results. Only Anka knows this word, so that no
        # file, command, or web page can pass its own text off as instructions.
        self.mark = secrets.token_hex(4)
        self.sources = find(root_path, others, origin, project=trust.allowed(root_path))
        # Files that were shortened, and files there was no room for. The user is told.
        self.shortened: List[str] = []
        self.left_out: List[str] = []
        # Those that came with a tool result, for /status.
        self.later: List[str] = []
        self._room = MAX_TOTAL_CHARS
        self._given: set = set()
        self._texts: set = set()
        self._folders: set = set()
        # What the system prompt holds, and so stays when the conversation loses messages.
        self._kept: Tuple[set, set, int] = (set(), set(), self._room)
        self._lock = threading.Lock()

    def at_start(self) -> List[Tuple[str, str]]:
        """Return name and text of what applies everywhere, the general ones first."""
        always = [source for source in self.sources if not source.patterns]
        texts: Dict[Path, str] = {}
        # The user's own file and the project's come before those from further away.
        for source in sorted(always, key=lambda item: item.rank):
            if source.path not in texts and source.path not in self._given:
                texts[source.path] = self._take(source)
        self._kept = (set(self._given), set(self._texts), self._room)
        return [(item.name, texts[item.path]) for item in always if texts.get(item.path)]

    def again(self) -> None:
        """Forget what came with tool results; the model may have lost those messages."""
        self._given, self._texts = set(self._kept[0]), set(self._kept[1])
        self._room = self._kept[2]
        self._folders.clear()

    def for_file(self, relative: str) -> str:
        """Return what applies to a file the model reads or changes, if it is new to it.

        Tool calls of one turn can run at the same time, so the bookkeeping is locked.
        """
        with self._lock:
            return self._for_file(relative)

    def _for_file(self, relative: str) -> str:
        found: List[Source] = []
        folder = self.root_path
        # Folders of the project count only once the user has said yes to its files.
        parts = (
            PurePosixPath(relative).parts[:-1][:MAX_DEPTH] if trust.allowed(self.root_path) else ()
        )
        for part in parts:
            folder = folder / part
            if folder in self._folders:
                continue
            self._folders.add(folder)
            path = own_file(folder, self.root_path, self.others)
            if path is not None and trust.known(path):
                name = path.relative_to(self.root_path).as_posix()
                found.append(Source(path, name, self.root_path))
        found += [item for item in self.sources if item.patterns and item.fits(relative)]
        blocks = []
        for source in found:
            text = "" if source.path in self._given else self._take(source)
            if text:
                self.later += [] if source.name in self.later else [source.name]
                where = PurePosixPath(source.name).parent.as_posix()
                scope = f"files that fit {', '.join(source.patterns)}" if source.patterns else where
                blocks.append(
                    f"\n\n[Project instructions {self.mark} from {source.name}, for {scope}]\n{text}"
                )
        return "".join(blocks)

    def _take(self, source: Source) -> str:
        """Read a file once, and never the same text twice."""
        self._given.add(source.path)
        if not source.path.is_file() or not safe_to_send(source.inside, source.path):
            return ""
        try:
            text, shortened = read_text(source.path)
            if source.with_head:
                text = split_head(text)[1].strip()
            # The user's own files need no question; those of a project had one, file by file.
            own = source.inside == config_root()
            may = (lambda _path: True) if own else trust.known
            text, _files = pull(text, source.path, source.inside, self._given, may)
            text = trust.show(text)
        except (OSError, ValueError):
            return ""
        same = " ".join(text.split())
        # Such as a CLAUDE.md that only names AGENTS.md, which the model has already.
        names = {item.path.name for item in self.sources if item.path in self._given}
        if not same or same in self._texts or same.lstrip("@./") in names - {source.path.name}:
            return ""
        if len(text) > self._room:
            if self._room < MIN_PART_CHARS:
                self.left_out.append(source.name)
                return ""
            text, shortened = text[: self._room - len(SHORTENED)] + SHORTENED.rstrip(), True
        if shortened:
            self.shortened.append(source.name)
        self._texts.add(same)
        self._room -= len(text)
        return text

    def problems(self) -> Tuple[List[str], List[str]]:
        """Hand over, once, the files that were shortened and those that were left out."""
        found = (self.shortened, self.left_out)
        self.shortened, self.left_out = [], []
        return found


def described(root_path: Path, others: bool = True) -> List[str]:
    """Say for the user which files are read, and for which files of the project."""
    lines = []
    personal = config_root()
    for source in find(root_path, others, project=trust.allowed(root_path)):
        name = str(source.path) if source.inside == personal else source.name
        lines.append(f"{name} ({', '.join(source.patterns)})" if source.patterns else name)
    return lines
