# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka sync FOLDER`: the notes (memory) and skills of this computer meet those of a folder.

The folder is one of the user's own (a synced drive, a checkout of their private repository).
Only memory and skills go, never settings (a settings file can start programs and send data), and
never keys: the same rules as `anka backup` decide what goes. Nothing moves without `--yes`, and the
plan is shown first, also the first time. Nothing is deleted: a file removed on one side comes back
from the other. When both sides changed a file since the last sync, both versions are kept under
the file name and a `.conflict-` name, on both sides.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from anka.cli import backup_cmd
from anka.cli.language import t
from anka.workspace import atomic_write, config_root

SYNCED = ("memory", "skills")
MAX_BYTES = 1_000_000
TIMEOUT_SECONDS = 30


class SyncError(RuntimeError):
    pass


@dataclass
class Step:
    name: str
    action: str  # "to_folder", "to_computer", "conflict" or "same"
    reason: str = ""


def _digest(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _synced_name(name: str) -> bool:
    return name.split("/", 1)[0] in SYNCED and backup_cmd._allowed_name(name)


def local_files(base: Path) -> Dict[str, bytes]:
    """The notes and skills of this computer, with the keys left out."""
    found: Dict[str, bytes] = {}
    for name, reason in backup_cmd._candidates(base, conversations=False):
        if reason is not None or not _synced_name(name):
            continue
        path = base / name
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        data = backup_cmd._without_keys(name, text)
        if data is not None and len(data) <= MAX_BYTES:
            found[name] = data
    return found


def folder_files(folder: Path) -> Dict[str, bytes]:
    """The same kind of files in the folder; links and names of other kinds are not read."""
    found: Dict[str, bytes] = {}
    if not folder.is_dir():
        return found
    for sub in SYNCED:
        top = folder / sub
        if not top.is_dir() or top.is_symlink():
            continue
        for path in sorted(top.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            name = path.relative_to(folder).as_posix()
            if not _synced_name(name) or not backup_cmd._inside(path, folder):
                continue
            if path.stat().st_size > MAX_BYTES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            # A file of the folder that holds a key is not taken in, as with the local ones.
            data = backup_cmd._without_keys(name, text)
            if data is not None:
                found[name] = data
    return found


def _state_file() -> Path:
    return config_root() / "sync-state.json"


def load_state(folder: Path) -> Dict[str, str]:
    """The digests at the last sync with this folder; none when the last sync was with another."""
    try:
        data = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("folder") != str(folder):
        return {}
    known = data.get("known")
    return dict(known) if isinstance(known, dict) else {}


def save_state(folder: Path, known: Dict[str, str]) -> None:
    atomic_write(
        _state_file(),
        json.dumps({"folder": str(folder), "known": known}, indent=1).encode("utf-8"),
    )


def plan(local: Dict[str, bytes], remote: Dict[str, bytes], known: Dict[str, str]) -> List[Step]:
    """What each file needs. Files are never deleted: a missing file is taken back from the other side."""
    steps: List[Step] = []
    for name in sorted(set(local) | set(remote)):
        here, there = _digest(local.get(name)), _digest(remote.get(name))
        before = known.get(name)
        if here == there:
            steps.append(Step(name, "same"))
        elif there is None:
            steps.append(Step(name, "to_folder"))
        elif here is None:
            steps.append(Step(name, "to_computer"))
        elif before == here:
            steps.append(Step(name, "to_computer"))
        elif before == there:
            steps.append(Step(name, "to_folder"))
        else:
            steps.append(Step(name, "conflict"))
    return steps


def conflict_name(name: str, stamp: str) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot or "/" in ext:
        return f"{name}.conflict-{stamp}"
    return f"{stem}.conflict-{stamp}.{ext}"


def apply(
    steps: List[Step],
    base: Path,
    folder: Path,
    local: Dict[str, bytes],
    remote: Dict[str, bytes],
    known: Dict[str, str],
    stamp: str,
) -> List[str]:
    """Carry out the plan. The state is written after each file, so an interruption repeats little."""
    lines: List[str] = []
    for step in steps:
        if step.action == "same":
            known[step.name] = _digest(local[step.name]) or ""
            continue
        if step.action == "to_folder":
            _write(folder / step.name, local[step.name])
            known[step.name] = _digest(local[step.name]) or ""
            lines.append(t("Sent: {name}", name=step.name))
        elif step.action == "to_computer":
            _write(base / step.name, remote[step.name])
            known[step.name] = _digest(remote[step.name]) or ""
            lines.append(t("Took back: {name}", name=step.name))
        else:
            other = conflict_name(step.name, stamp)
            # Both sides get both versions: the local one under the name, the other beside it.
            _write(base / other, remote[step.name])
            _write(folder / other, remote[step.name])
            _write(folder / step.name, local[step.name])
            known[other] = _digest(remote[step.name]) or ""
            known[step.name] = _digest(local[step.name]) or ""
            lines.append(
                t("Both changed, both kept: {name} and {other}", name=step.name, other=other)
            )
        save_state(folder, known)
    return lines


def _write(target: Path, data: bytes) -> None:
    if target.is_symlink():
        raise SyncError(t("A link is not written: {name}", name=target.name))
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, data)


PUBLIC_PAGE = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def privacy(folder: Path) -> Tuple[str, str]:
    """Whether a folder's GitHub repository is private: "private", "public" or "unknown", and why.

    Only the git remote and the GitHub command gh are asked, both on this computer. Nothing is pushed.
    """
    git = shutil.which("git")
    if not git:
        return "unknown", t("git is not installed, so the folder cannot be checked")
    try:
        inside = subprocess.run(
            [git, "-C", str(folder), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown", t("git did not answer")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return "unknown", t("the folder is not a git repository, so its privacy cannot be checked")
    remote = subprocess.run(
        [git, "-C", str(folder), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    match = PUBLIC_PAGE.search(remote.stdout.strip()) if remote.returncode == 0 else None
    if match is None:
        return "unknown", t("the repository has no GitHub remote named origin")
    owner, name = match.group(1), match.group(2)
    gh = shutil.which("gh")
    if not gh:
        return "unknown", t("the GitHub command gh is not installed, so privacy cannot be asked")
    try:
        answer = subprocess.run(
            [gh, "repo", "view", f"{owner}/{name}", "--json", "isPrivate", "--jq", ".isPrivate"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown", t("gh did not answer")
    word = answer.stdout.strip().lower()
    if answer.returncode != 0 or word not in ("true", "false"):
        return "unknown", t("gh could not tell whether {repo} is private", repo=f"{owner}/{name}")
    if word == "true":
        return "private", t("{repo} is private on GitHub", repo=f"{owner}/{name}")
    return "public", t("{repo} is public on GitHub", repo=f"{owner}/{name}")


def run(
    folder_text: str, yes: bool, base: Optional[Path] = None, accept_unknown: bool = False
) -> Tuple[List[str], bool]:
    """Show the plan; with ``yes`` carry it out. Returns the lines to show and whether it applied.

    A public repository is refused. When its privacy cannot be known, the plan says so, and the
    sync needs ``accept_unknown`` as well as ``yes``. Nothing is committed or pushed.
    """
    folder = Path(folder_text).expanduser().resolve()
    if not folder.is_dir():
        raise SyncError(t("The folder does not exist: {folder}", folder=str(folder)))
    status, reason = privacy(folder)
    if status == "public":
        raise SyncError(
            t(
                "Not synced: {reason}. Keep notes in a private repository or a folder.",
                reason=reason,
            )
        )
    base = base or config_root()
    local = local_files(base)
    remote = folder_files(folder)
    known = load_state(folder)
    steps = plan(local, remote, known)
    lines = [t("Sync with {folder}", folder=str(folder))]
    changes = [step for step in steps if step.action != "same"]
    if not changes:
        lines.append(t("Nothing to sync: the notes and skills are the same"))
        return lines, False
    for step in changes:
        verb = {
            "to_folder": t("send"),
            "to_computer": t("take back"),
            "conflict": t("both changed: keep both"),
        }[step.action]
        lines.append(f"  {verb}: {step.name}")
    lines.append(f"  {reason}")
    if status == "unknown" and not accept_unknown:
        lines.append(t("Privacy cannot be known here: add --accept-unknown to sync anyway."))
        return lines, False
    if not yes:
        lines.append(t("Run anka sync {folder} --yes to do this.", folder=folder_text))
        return lines, False
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    lines += apply(steps, base, folder, local, remote, dict(known), stamp)
    return lines, True
