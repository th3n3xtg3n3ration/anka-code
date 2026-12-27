# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One zip file with your Anka: settings, notes, helpers, recipes, agents, skills and conversations.

What goes in is a list of names, so anything not on it stays out. Credentials, keys, lock files and
trust decisions are never on it, and a file whose text holds a key shape is left out and named.
A backup from elsewhere is data: its names, links, sizes and checksums are checked before anything
is written, and settings that make Anka run something are restored only after a separate yes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import stat
import tempfile
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml
from pydantic import ValidationError

from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.language import counted, t
from anka.cli.settings import HARMLESS
from anka.cli.ui.style import printable
from anka.workspace import atomic_write, config_root

FORMAT = "anka-backup"
VERSION = 1
MANIFEST = "ANKA-BACKUP.json"
MAX_FILE_BYTES = 20_000_000
MAX_TOTAL_BYTES = 300_000_000
MAX_MEMBERS = 5_000
# A member that packs better than this is taken for a zip bomb.
MAX_RATIO = 100
MIN_RATIO_BYTES = 1_000_000

TOP_FILES = ("anka.yaml", "AGENTS.md", "language", "look.json")
# Folder -> the endings of the files that go in; skills keep whole trees, so None there.
FOLDERS: Dict[str, Optional[Tuple[str, ...]]] = {
    "memory": (".json",),
    "helpers": (".json",),
    "recipes": (".md",),
    "agents": (".md", ".json"),
    "commands": (".md",),
    "styles": (".md",),
    "skills": None,
    "sessions": (".json",),
}
SKILL_DEPTH = 6
# Settings that only please the eye or the ear. Every other one that differs may make Anka run, send,
# allow or spend something: it is listed by name on a restore and set only after a separate yes.
QUIET_KEYS = HARMLESS - {"private_files"}
# A state before a restore can be large and private: only the last few are kept.
KEPT_BEFORE = 3
HIDDEN = "[hidden]"
SECRET_NAME = re.compile(
    r"(?i)credential|keyring|secret|token|password|pairing|sign-ins|^lock$|\.lock$|\.env|\.tmp$|\.(pem|key|p12|pfx)$"
)
# Shapes of keys and secrets in text. A value written as ${NAME} or as a variable name is a
# reference, not a secret, and is let through.
KEY_SHAPES = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
KEY_VALUE = re.compile(
    r"(?i)(?:api[_-]?key|secret|password|passwd|token|credential)[A-Za-z_]*[\"']?\s*[:=]\s*"
    r"[\"']?([^\s\"',}]{12,})"
)
ENV_NAMED = re.compile(r"[A-Z][A-Z0-9]*_[A-Z0-9_]*$|\$\{")


class BackupError(RuntimeError):
    """A backup that cannot be made, or one that cannot be used."""


@dataclass
class Report:
    """What a backup holds, for the user to read."""

    path: Path
    files: List[str]
    left_out: List[Tuple[str, str]]
    size: int
    conversations: bool


@dataclass
class Change:
    name: str
    status: str  # "new", "changed" or "same"


@dataclass
class Plan:
    """A backup as it would be restored: what is added, what changes, which settings run things."""

    source: Path
    created: str
    changes: List[Change]
    run: List[str]
    contents: Dict[str, bytes] = field(repr=False)


@dataclass
class Restored:
    before: Optional[Path]
    written: List[str]
    run_kept: List[str]


def _secret_name(name: str) -> bool:
    return bool(SECRET_NAME.search(name))


def _allowed_name(name: str) -> bool:
    """Whether a name may be in a backup: a file of the list, in the place the list gives."""
    if "\\" in name or ":" in name:
        return False
    parts = PurePosixPath(name).parts
    if not parts or PurePosixPath(name).as_posix() != name:
        return False
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        return False
    if any(_secret_name(part) for part in parts) or not name.isprintable():
        return False
    if len(parts) == 1:
        return parts[0] in TOP_FILES
    folder = parts[0]
    if folder not in FOLDERS:
        return False
    if folder == "skills":
        return len(parts) <= SKILL_DEPTH
    if len(parts) != 2:
        return False
    return parts[1].endswith(FOLDERS[folder] or ())


def _known_keys() -> List[str]:
    """The keys in this computer's environment."""
    ends = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
    return [value for name, value in os.environ.items() if name.endswith(ends) and len(value) >= 8]


def masked(text: str) -> str:
    """The text with everything that looks like a key hidden; the same text when nothing does."""
    for shape in KEY_SHAPES:
        text = shape.sub(HIDDEN, text)
    for value in _known_keys():
        text = text.replace(value, HIDDEN)

    def hide(match: "re.Match[str]") -> str:
        value = match.group(1)
        if ENV_NAMED.match(value):
            return match.group(0)
        return match.group(0)[: match.start(1) - match.start(0)] + HIDDEN

    return KEY_VALUE.sub(hide, text)


def _without_keys(name: str, text: str) -> Optional[bytes]:
    """What of a file may go into a backup; None when it must stay out.

    A conversation often shows a line of code that looks like a password: that line is hidden and
    the rest kept. Any other file would no longer mean the same, so it stays out as a whole.
    """
    clean = masked(text)
    if clean == text:
        return text.encode("utf-8")
    if not name.startswith("sessions/"):
        return None
    try:
        json.loads(clean)
    except ValueError:
        return None
    return clean.encode("utf-8")


def _candidates(base: Path, conversations: bool) -> List[Tuple[str, Optional[str]]]:
    """Every name that may go in, with the reason it stays out (None when it goes in).

    Names are judged relative to the folder, so a folder such as ``~/.anka`` does not hide them.
    """
    found: List[Tuple[str, Optional[str]]] = []

    def take(path: Path) -> None:
        name = path.relative_to(base).as_posix()
        if path.is_symlink() or not _inside(path, base):
            found.append((name, t("a link")))
        elif _allowed_name(name):
            found.append((name, None))
        elif _secret_name(name):
            found.append((name, t("a name of credentials")))

    for top in TOP_FILES:
        if (base / top).is_file() or (base / top).is_symlink():
            take(base / top)
    for folder, endings in FOLDERS.items():
        if folder == "sessions" and not conversations:
            continue
        root = base / folder
        if not root.is_dir() or root.is_symlink():
            if root.is_symlink():
                found.append((folder, t("a link")))
            continue
        if folder == "skills":
            paths = sorted(root.rglob("*"))
        else:
            paths = sorted(root.iterdir(), key=lambda p: p.name)
            paths = [p for p in paths if p.name.endswith(endings or ())]
        for path in paths:
            if path.is_file() or path.is_symlink():
                take(path)
    return found


def _inside(path: Path, base: Path) -> bool:
    """Whether the file, with its links followed, is still in the folder."""
    try:
        path.resolve().relative_to(base.resolve())
    except (ValueError, OSError):
        return False
    return True


def build(
    target: Path, conversations: bool = True, root: Optional[Path] = None, whole: bool = False
) -> Report:
    """Write the backup to ``target``; an existing file is never written over.

    ``whole`` keeps keys that stand in the files: for the state before a restore, which stays in
    the same private folder as those files.
    """
    base = (root or config_root()).resolve()
    if target.exists() or target.is_symlink():
        raise BackupError(t("{path} exists: a backup is never written over a file", path=target))
    files: List[Tuple[str, bytes]] = []
    left: List[Tuple[str, str]] = []
    for name, reason in _candidates(base, conversations):
        if reason:
            left.append((name, reason))
            continue
        path = base / name
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                left.append((name, t("too large")))
                continue
            data = path.read_bytes()
        except OSError:
            left.append((name, t("cannot be read")))
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None and not name.startswith("skills/"):
            left.append((name, t("not text")))
            continue
        if text is not None and not whole:
            clean = _without_keys(name, text)
            if clean is None:
                left.append((name, t("holds a key shape, so it is not kept")))
                continue
            data = clean if clean != text.encode("utf-8") else data
        files.append((name, data))
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "created": now,
        "conversations": conversations,
        "files": [
            {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in files
        ],
        "left_out": [{"name": name, "reason": reason} for name, reason in left],
    }
    _write(target, manifest, files)
    return Report(
        path=target,
        files=[name for name, _ in files],
        left_out=left,
        size=target.stat().st_size,
        conversations=conversations,
    )


def _write(target: Path, manifest: Dict[str, Any], files: List[Tuple[str, bytes]]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp makes the file 0600; it is named beside the target, then linked or renamed into it.
    fd, temp = tempfile.mkstemp(prefix=".anka-backup-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(MANIFEST, json.dumps(manifest, indent=2).encode("utf-8"))
                for name, data in files:
                    archive.writestr(name, data)
            handle.flush()
            os.fsync(handle.fileno())
        _publish(Path(temp), target)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def _publish(temp: Path, target: Path) -> None:
    try:
        os.link(temp, target)  # Fails when the target exists, even if it appears meanwhile.
    except FileExistsError:
        raise BackupError(
            t("{path} exists: a backup is never written over a file", path=target)
        ) from None
    except OSError:
        if target.exists():
            raise BackupError(
                t("{path} exists: a backup is never written over a file", path=target)
            ) from None
        os.replace(temp, target)


def inspect(source: Path, root: Optional[Path] = None) -> Plan:
    """Check a backup from elsewhere and say what restoring it would change; nothing is written."""
    try:
        return _inspect(source, root)
    except BackupError:
        raise
    # A made or broken zip fails in many ways: packed oddly, encrypted, a list of another form.
    except (RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise BackupError(t("{path} is not an Anka backup", path=source)) from exc
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:
        raise BackupError(t("{path} is not an Anka backup", path=source)) from exc


def _inspect(source: Path, root: Optional[Path]) -> Plan:
    base = (root or config_root()).resolve()
    if not source.is_file() or not zipfile.is_zipfile(source):
        raise BackupError(t("{path} is not an Anka backup", path=source))
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_MEMBERS:
            raise BackupError(t("the backup holds too many files"))
        total = 0
        for info in infos:
            name = info.filename
            if info.is_dir():
                raise BackupError(t("a folder in the backup: {name}", name=name))
            if not _allowed_name(name) and name != MANIFEST:
                raise BackupError(t("a name that is not allowed: {name}", name=name))
            if stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                raise BackupError(t("a link in the backup: {name}", name=name))
            if info.file_size > MAX_FILE_BYTES:
                raise BackupError(t("too large: {name}", name=name))
            if info.file_size > MIN_RATIO_BYTES and info.file_size > MAX_RATIO * max(
                info.compress_size, 1
            ):
                raise BackupError(t("packed too tightly: {name}", name=name))
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise BackupError(t("the backup is too large when unpacked"))
        names = [info.filename for info in infos]
        if MANIFEST not in names:
            raise BackupError(t("not a backup of Anka: no list in it"))
        manifest = json.loads(_read_bounded(archive, MANIFEST).decode("utf-8"))
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise BackupError(t("not a backup of Anka: no list in it"))
        if manifest.get("version") != VERSION:
            raise BackupError(t("this backup is from another version of Anka"))
        listed = {entry["name"]: entry for entry in manifest.get("files", [])}
        if set(names) - {MANIFEST} != set(listed):
            raise BackupError(t("the list in the backup and its files differ"))
        contents: Dict[str, bytes] = {}
        for name, entry in listed.items():
            data = _read_bounded(archive, name)
            if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
                raise BackupError(t("the checksum of {name} is wrong", name=name))
            contents[name] = data
    run: List[str] = []
    other_same = False
    if "anka.yaml" in contents:
        incoming = _settings(contents["anka.yaml"])
        try:
            # A settings file that Anka cannot start with is refused before anything is written.
            AnkaCLIConfig.model_validate(incoming)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise BackupError(
                t(
                    "the settings in the backup are not valid: {problem}",
                    problem=f"{where}: {first['msg']}",
                )
            ) from None
        current = _settings_file(base / "anka.yaml")
        run = [
            key
            for key in sorted({*incoming, *current} - QUIET_KEYS, key=str)
            if _counts(incoming.get(key)) != _counts(current.get(key))
        ]
        other_same = _quiet(incoming) == _quiet(current)
    changes = []
    for name, data in sorted(contents.items()):
        path = base / name
        if not path.is_file():
            changes.append(Change(name, "new"))
        elif path.read_bytes() == data or (name == "anka.yaml" and other_same):
            # Settings that differ only in the ones that run things count as the same here.
            changes.append(Change(name, "same"))
        else:
            changes.append(Change(name, "changed"))
    return Plan(
        source=source,
        created=printable(str(manifest.get("created", "")))[:40],
        changes=changes,
        run=run,
        contents=contents,
    )


def _read_bounded(archive: zipfile.ZipFile, name: str) -> bytes:
    with archive.open(name) as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise BackupError(t("too large: {name}", name=name))
    return data


def _settings(data: bytes) -> Dict[str, Any]:
    try:
        value = yaml.safe_load(data.decode("utf-8")) or {}
    except (UnicodeDecodeError, yaml.YAMLError):
        raise BackupError(t("the settings in the backup are not readable")) from None
    if not isinstance(value, dict):
        raise BackupError(t("the settings in the backup are not readable"))
    return value


def _settings_file(path: Path) -> Dict[str, Any]:
    """The settings as they are now; a file that cannot be read counts as empty."""
    try:
        return _settings(path.read_bytes())
    except (OSError, BackupError):
        return {}


def _counts(value: Any) -> Any:
    """A setting as it counts for a comparison: an empty one is the same as none, off is not."""
    return None if value in ({}, [], "") else value


def _quiet(data: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in data.items() if key in QUIET_KEYS}


def apply(plan: Plan, allow_run: bool, root: Optional[Path] = None) -> Restored:
    """Write the files that differ, after saving the present state as a backup of its own.

    The settings that run things keep their present values unless ``allow_run``.
    """
    base = (root or config_root()).resolve()
    status = {change.name: change.status for change in plan.changes}
    todo = [
        name
        for name in sorted(plan.contents)
        if status[name] != "same" or (name == "anka.yaml" and allow_run and plan.run)
    ]
    if not todo:
        return Restored(before=None, written=[], run_kept=[] if allow_run else list(plan.run))
    moment = dt.datetime.now()
    for name in todo:  # A linked folder leads elsewhere: a backup changes nothing there.
        if not _inside(base / name, base):
            raise BackupError(t("a link: {name} was not restored, and nothing else", name=name))
    folder = base / "backups"
    while True:  # The clock of Windows is coarse: two restores can fall on one tick.
        first = folder / f"before-restore-{moment:%Y%m%d-%H%M%S-%f}.zip"
        if not first.exists():
            break
        moment += dt.timedelta(microseconds=1)
    saved = build(first, root=base, whole=True)
    lost = [name for name in todo if (base / name).exists() and name not in saved.files]
    if lost:
        raise BackupError(
            t("{name} could not be kept first, so nothing was restored", name=lost[0])
        )
    before = saved.path
    for old in sorted(folder.glob("before-restore-*.zip"))[:-KEPT_BEFORE]:
        old.unlink()
    kept: List[str] = []
    written: List[str] = []
    for name in todo:
        data = plan.contents[name]
        if name == "anka.yaml" and plan.run and not allow_run:
            incoming = _settings(data)
            current = _settings_file(base / "anka.yaml")
            merged = {key: value for key, value in incoming.items() if key not in plan.run}
            merged.update({key: current[key] for key in plan.run if key in current})
            kept = list(plan.run)
            data = yaml.safe_dump(merged, sort_keys=False, allow_unicode=True).encode("utf-8")
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, data)
        written.append(name)
    return Restored(
        before=before, written=written, run_kept=kept or ([] if allow_run else list(plan.run))
    )


def _ask_default_no(question: str) -> bool:
    import typer

    return typer.confirm(question, default=False)


def run_backup(target: Optional[Path], no_conversations: bool) -> Report:
    """`anka backup`: the file in the folder you name, or one with a date in the current folder."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = (target or Path.cwd() / f"anka-backup-{stamp}.zip").expanduser()
    return build(path.resolve(), conversations=not no_conversations)


def backup_lines(report: Report) -> List[str]:
    lines = [
        t("Backup written: {path}", path=report.path),
        t(
            "{count} in it, about {size}.",
            count=_count_text(len(report.files)),
            size=_size(report.size),
        ),
    ]
    if report.conversations:
        lines.append(
            t("It holds your conversations. They may hold private text: keep the file private.")
        )
    else:
        lines.append(t("It holds no conversations."))
    for name, reason in report.left_out:
        lines.append(t("Left out {name}: {reason}", name=name, reason=reason))
    return lines


def _count_text(count: int) -> str:
    return counted(count, "{count} file", "{count} files").format(count=count)


def _size(size: int) -> str:
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    return f"{max(size, 1) / 1_000:.0f} kB"


def restore_lines(plan: Plan) -> List[str]:
    lines = [t("Backup of {when}:", when=plan.created or "?")]
    if any(change.status != "same" for change in plan.changes):
        lines.append(
            t(
                "What it holds will guide Anka from then on: restore only a backup you made yourself."
            )
        )
    for change in plan.changes:
        if change.status == "same":
            continue
        verb = t("Would add") if change.status == "new" else t("Would change")
        lines.append(f"  {verb}: {change.name}")
    if not any(change.status != "same" for change in plan.changes):
        lines.append(t("Nothing to restore: the backup is the same as now."))
    return lines


def run_restore(
    source: Path,
    yes: bool,
    at_terminal: bool,
    say: Callable[[str], None],
    root: Optional[Path] = None,
) -> bool:
    """`anka backup --restore`: show the plan, ask, save the present state, then restore.

    Returns whether files were written. The settings that make Anka run something are asked
    about on their own, default no; ``yes`` never sets them.
    """
    plan = inspect(source, root=root)
    for line in restore_lines(plan):
        say(line)
    files_pending = any(change.status != "same" for change in plan.changes)
    if not files_pending and not plan.run:
        return False
    if files_pending and not yes:
        if not at_terminal:
            raise BackupError(
                t("Restoring needs a terminal, or --yes to skip the question about files")
            )
        if not _ask_default_no(
            t("Restore these files? The present state is kept first as a backup.")
        ):
            say(t("Restore cancelled."))
            return False
    allow_run = False
    if plan.run:
        say(
            t(
                "These settings make Anka run, send, allow or spend something, and differ: {names}",
                names=", ".join(plan.run),
            )
        )
        if at_terminal and _ask_default_no(
            t("Set these settings from the backup too? Default is no.")
        ):
            allow_run = True
        else:
            say(t("They stay as they are."))
    result = apply(plan, allow_run=allow_run, root=root)
    if not result.written:
        return False
    say(t("Restored {count} files.", count=len(result.written)))
    say(t("The state before is kept in {path}.", path=result.before))
    return True
