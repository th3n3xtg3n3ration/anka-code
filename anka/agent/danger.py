# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands and addresses that Anka refuses, or asks about whatever the rules say.

Commands are read with ``take_apart``, so wrappers, quotes, options and variables are seen. A
command that only mentions a dangerous one, such as ``echo "rm -rf /"``, is no match.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable, List, Optional, Sequence
from urllib.parse import unquote, urlsplit

from anka.agent.policy import Taken, take_apart
from anka.cli.language import t
from anka.private_files import is_private
from anka.screen.privacy import redact

REMOVE_REASON = "it deletes or changes all of the root, the home folder or a system folder"
DISK_REASON = "it formats or wipes a disk"
DEVICE_REASON = "it writes straight onto a disk device"
SHUTDOWN_REASON = "it turns the computer off"
PUSH_REASON = "it force-pushes or mirrors a repository, or deletes its main branch on a remote"
FORK_REASON = "it is a fork bomb"

# Long enough that it carries data rather than a page: base64, hex or percent-encoded.
LONG_LUMP = re.compile(r"[A-Za-z0-9+/=_-]{201,}|(?:%[0-9A-Fa-f]{2}){67,}")
DISK = re.compile(r"/dev/(r?disk|[shv]d|xvd|nvme|mmcblk|loop|md|mapper/|cd|sr)", re.IGNORECASE)
HOME_WORDS = ("~", "$home", "${home}", "%userprofile%", "$env:userprofile", "${env:userprofile}")
SYSTEM_FOLDERS = {
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib32",
    "/lib64",
    "/opt",
    "/proc",
    "/root",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
    "/system",
    "/library",
    "/applications",
    "/users",
    "/home",
    "/volumes",
    "/private",
    "/cores",
}
WINDOWS_FOLDERS = {"/windows", "/users", "/program files", "/program files (x86)", "/programdata"}
DEFAULT_BRANCHES = {"main", "master"}
REMOVERS = {"rd", "rmdir", "del", "erase", "remove-item"}
ROOT_TOOLS = {"chmod", "chown", "chgrp"}
DATABASES = {"psql", "mysql", "mariadb", "sqlite3"}
DISK_TOOLS = {"mkfs", "newfs", "diskpart", "format", "format-volume", "clear-disk"}
ERASE_VERBS = {"erasedisk", "erasevolume", "partitiondisk", "zerodisk", "secureerase"}
PLAIN_PAIRS = {
    "terraform": ["destroy"],
    "kubectl": ["delete"],
    "npm": ["publish"],
    "pnpm": ["publish"],
    "twine": ["upload"],
}
MAX_LOCKED = 20_000


def _name(word: str) -> str:
    return str(word).replace("\\", "/").rpartition("/")[2].lower()


def _is_option(word: str) -> bool:
    return word.startswith("-") and word not in ("-", "--")


def _options(words: Sequence[str]) -> List[str]:
    """The options before "--"."""
    found: List[str] = []
    for word in words:
        if word == "--":
            break
        if _is_option(word):
            found.append(word)
    return found


def _operands(words: Sequence[str]) -> List[str]:
    """The words after the program that are not options; "--" ends the options.

    ``words[0]`` is the program or the subcommand, so it is never an operand.
    """
    rest = list(words[1:])
    if "--" in rest:
        cut = rest.index("--")
        return [w for w in rest[:cut] if not _is_option(w)] + rest[cut + 1 :]
    return [w for w in rest if not _is_option(w)]


def _resolved(word: str, cwd: Optional[str], home: str) -> str:
    """Where a path word leads: home for "~" and its variables, absolute, with no . or .. parts."""
    text = str(word).replace("\\", "/")
    lowered = text.lower()
    for prefix in HOME_WORDS:
        if lowered == prefix or lowered.startswith(prefix + "/"):
            text = home + text[len(prefix) :]
            break
    if not re.match(r"^[A-Za-z]:", text) and not text.startswith("/"):
        if cwd is None:
            return text  # Relative to a folder not known here: nothing is made of it.
        text = cwd.replace("\\", "/").rstrip("/") + "/" + text
    text = re.sub(r"/+", "/", text)
    prefix = ""
    if re.match(r"^[A-Za-z]:", text):
        prefix, text = text[:2].upper(), text[2:]
    stack: List[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if stack:
                stack.pop()
        else:
            stack.append(part)
    if stack and stack[-1] in ("*", ".*"):
        stack.pop()  # "/*" means everything in the root, so the folder itself is the target.
    return prefix + "/" + "/".join(stack)


def _whole_computer(path: str, home: str) -> bool:
    """Whether a removal of this path would take the root, the home folder or a system folder."""
    if not path:
        return False  # An empty word removes nothing.
    lowered = path.lower()
    drive = re.match(r"^([a-z]):", lowered)
    rest = lowered[2:] if drive else lowered
    if rest.rstrip("/") == "":
        return True
    if home and lowered.rstrip("/") == home.lower().rstrip("/"):
        return True
    if rest.rstrip("/") in SYSTEM_FOLDERS:
        return True
    return bool(drive) and rest.rstrip("/") in WINDOWS_FOLDERS


def _is_windows_flag(word: str) -> bool:
    return bool(re.fullmatch(r"/[A-Za-z?]", word))


def _removes_whole_computer(words: Sequence[str], cwd: Optional[str], home: str) -> bool:
    name = _name(words[0])
    options = _options(words)
    if name == "rm":
        letters = "".join(opt[1:] for opt in options if not opt.startswith("--"))
        if not ("r" in letters or "R" in letters or "--recursive" in options):
            return False
    elif name in REMOVERS:
        lowered = [str(w).lower() for w in words[1:]]
        if not any(w == "/s" or w.startswith("-recurse") for w in lowered):
            return False
    elif name == "find":
        if "-delete" not in words:
            return False
    else:
        return False
    targets = [w for w in _operands(words) if not _is_windows_flag(w)]
    return any(_whole_computer(_resolved(w, cwd, home), home) for w in targets)


def _recursive_rights(words: Sequence[str], cwd: Optional[str], home: str) -> bool:
    if _name(words[0]) not in ROOT_TOOLS:
        return False
    options = _options(words)
    if not any(
        opt == "--recursive" or (not opt.startswith("--") and "R" in opt) for opt in options
    ):
        return False
    return any(_whole_computer(_resolved(w, cwd, home), home) for w in _operands(words))


def _git_sub(words: Sequence[str]) -> List[str]:
    """What git was asked to do: its words from the subcommand on, past -C, -c and options."""
    rest = list(words[1:])
    while rest and rest[0] in ("-C", "-c"):
        rest = rest[2:]
    while rest and rest[0].startswith("-"):
        rest = rest[1:]
    return rest


def _forced_push(sub: Sequence[str]) -> bool:
    """A push that forces, mirrors, or deletes the main branch of a remote. ``sub[0]`` is push."""
    options = _options(sub)
    if "--mirror" in options or "--force" in options:
        return True
    if any(not opt.startswith("--") and "f" in opt[1:] for opt in options):
        return True
    operands = _operands(sub)  # Remote first, then the refs.
    refs = operands[1:]
    if any(ref.startswith("+") and len(ref) > 1 for ref in refs):
        return True
    names = {ref.lstrip(":").replace("refs/heads/", "", 1) for ref in refs}
    if any(ref.startswith(":") for ref in refs) and names & DEFAULT_BRANCHES:
        return True
    deleting = "--delete" in options or any(
        not opt.startswith("--") and "d" in opt[1:] for opt in options
    )
    return deleting and bool(set(refs) & DEFAULT_BRANCHES)


def _refusal(words: Sequence[str], cwd: Optional[str], home: str) -> str:
    """The reason to refuse these words as one command, or an empty text."""
    if not words:
        return ""
    name = _name(words[0])
    args = [str(w) for w in words[1:]]
    if name in DISK_TOOLS or name.startswith("mkfs."):
        return DISK_REASON
    if name == "diskutil" and any(w.lower() in ERASE_VERBS for w in args):
        return DISK_REASON
    if name == "dd" and any(w.startswith("of=") and DISK.match(w[3:]) for w in args):
        return DISK_REASON
    if name in ("shutdown", "halt", "poweroff"):
        return SHUTDOWN_REASON
    if name == "systemctl" and any(w in ("poweroff", "halt") for w in args):
        return SHUTDOWN_REASON
    if name == "init" and args[:1] == ["0"]:
        return SHUTDOWN_REASON
    if _removes_whole_computer(words, cwd, home) or _recursive_rights(words, cwd, home):
        return REMOVE_REASON
    if name == "git":
        sub = _git_sub(words)
        if sub[:1] == ["push"] and _forced_push(sub):
            return PUSH_REASON
    return ""


def refusal(command: str, cwd: Optional[str] = None, home: Optional[str] = None) -> str:
    """Why this shell command is refused in every mode, or an empty text.

    In a Windows path, a backslash would be read as a shell escape, so when a drive letter is
    followed by one, the backslashes are made slashes first.
    """
    text = command.replace("\\", "/") if re.search(r"[A-Za-z]:\\", command) else command
    taken = take_apart(text)
    home_folder = (home if home is not None else str(Path.home())).replace("\\", "/")
    for words in taken.tried:
        reason = _refusal(words, cwd, home_folder)
        if reason:
            return _said(reason)
    for target in taken.outputs:
        if DISK.match(target.replace("\\", "/")) or "physicaldrive" in target.lower():
            return _said(DEVICE_REASON)
    if _fork_bomb(text, taken):
        return _said(FORK_REASON)
    return ""


def _said(reason: str) -> str:
    return t(
        "refused whatever the rules say: {reason}. You can run it in your own terminal if you "
        "mean it",
        reason=t(reason),
    )


def _fork_bomb(command: str, taken: Taken) -> bool:
    """A function that starts itself twice in a pipe, as in ":(){ :|:& };:"."""
    if not re.search(r"\S\s*\(\s*\)\s*\{", command):
        return False
    counts: dict = {}
    for words in taken.simple:
        if len(words) == 1:
            counts[words[0]] = counts.get(words[0], 0) + 1
    return any(count >= 3 for count in counts.values())


# Commands that /undo cannot take back -----------------------------------------


def undoable(command: str) -> str:
    """What the command destroys that /undo cannot take back, or an empty text."""
    taken = take_apart(command)
    for words in taken.tried:
        found = _undoable(words)
        if found:
            return found
    databases = any(words and _name(words[0]) in DATABASES for words in taken.simple)
    if databases and any(_drops(word) for group in taken.simple for word in group):
        return "DROP TABLE or TRUNCATE"
    return ""


def _drops(word: str) -> bool:
    return bool(re.search(r"\b(drop\s+table|truncate)\b", str(word), re.IGNORECASE))


def _undoable(words: Sequence[str]) -> str:
    if not words:
        return ""
    name = _name(words[0])
    if name == "git":
        return _undoable_git(_git_sub(words), _options(words))
    sub = [str(w) for w in words[1:]]
    if name in PLAIN_PAIRS and sub[: len(PLAIN_PAIRS[name])] == PLAIN_PAIRS[name]:
        return f"{name} {sub[0]}"
    if name == "docker" and sub[:2] == ["volume", "rm"]:
        return "docker volume rm"
    if name == "gh" and sub[:2] in (["release", "delete"], ["repo", "delete"]):
        return f"gh {sub[0]} delete"
    return ""


def _undoable_git(sub: Sequence[str], options: Sequence[str]) -> str:
    if not sub:
        return ""
    verb = sub[0]
    letters = "".join(opt[1:] for opt in options if not opt.startswith("--"))
    if verb == "push":
        forces = any(opt.startswith("--force") for opt in options)
        forces = forces or any("f" in opt[1:] for opt in options if not opt.startswith("--"))
        forces = forces or any(ref.startswith("+") for ref in _operands(sub)[1:])
        return "git push --force" if forces else ""
    if verb == "reset" and "--hard" in options:
        return "git reset --hard"
    if verb == "clean" and ("f" in letters or "--force" in options) and "d" in letters:
        return "git clean -fd"
    if verb == "branch" and ("D" in letters or ("--delete" in options and "--force" in options)):
        return "git branch -D"
    return ""


# Addresses that carry data ----------------------------------------------------


def address_reason(url: str) -> str:
    """Why an address would send data to a site, or an empty text.

    The path, query and fragment are read: a key or token in them, or a long encoded lump.
    """
    parts = urlsplit(url)
    tail = f"{parts.path}?{parts.query}#{parts.fragment}"
    plain = unquote(tail)
    if redact(plain) != plain:
        return t("the address holds a secret, which would be sent to the site")
    if LONG_LUMP.search(tail):
        return t("the address holds a long encoded lump of data, which would be sent to the site")
    return ""


# Folders that are never written to ---------------------------------------------


def locked_paths(root: Path, patterns: Iterable[str]) -> List[Path]:
    """The files and folders of the project that match the never_write patterns."""
    globs = [str(pattern) for pattern in patterns]
    if not globs:
        return []
    found: List[Path] = []
    seen = 0
    for folder, names, files in os.walk(root):
        for name in [*names, *files]:
            seen += 1
            path = Path(folder) / name
            if is_private(path.relative_to(root).as_posix(), globs):
                found.append(path)
                if name in names:
                    names.remove(name)  # Everything under a locked folder is covered by it.
        if seen > MAX_LOCKED:
            break
    return found


ADMIN_LINE = "Anka was started as administrator (root): commands can do far more harm. Start it as your own user."


def started_as_admin() -> bool:
    """Whether this process runs as root, or as an administrator on Windows."""
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0
