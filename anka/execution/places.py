# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Places where a long job runs: a computer of the user's own, reached over SSH.

A job gets a copy of the files that git tracks in the project, minus private files, key-like
names and files that hold a known key. It runs there in its own folder, never in the user's
project, and what it changed comes back as a patch. The patch is checked for paths that leave the
project, and it is saved for the user to read; it is never applied here by Anka. Nothing is sent
before the user's yes, and the yes must be for the exact bytes and modes that were shown: a digest
of them is taken once, and the bytes that are sent are the very bytes that were hashed.

The user's own ssh program runs, with BatchMode: a password is never asked for or kept, and a host
key that is not known is refused. The places and jobs live in Anka's own folder, not in the project,
so a project's files cannot add a place or choose where a job goes.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union

from anka.agent import hidden
from anka.agent.outside import SECRET_NAME
from anka.agent.permissions import SHELL_SYNTAX
from anka.cli.language import t
from anka.private_files import is_private, patterns_for
from anka.workspace import SIGN_IN_FOLDER, atomic_write, config_root

NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
# A user@host or a name from the user's ssh config; a leading dash would be read as an option.
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?:@[A-Za-z0-9][A-Za-z0-9._-]{0,63})?")
JOB_ID = re.compile(r"[0-9a-f]{12}")

MAX_FILES = 5_000
MAX_FILE_BYTES = 2_000_000
MAX_TOTAL_BYTES = 50_000_000
MAX_PATCH_BYTES = 5_000_000
MAX_TASK_CHARS = 4_000
MAX_BUDGET_USD = 100.0

# BatchMode: no password, passphrase or question is asked. StrictHostKeyChecking=yes: a host key
# that is not known is refused, never added. The host is given after "--", so it is never an option.
SSH_OPTIONS = (
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "PasswordAuthentication=no",
    "-o",
    "KbdInteractiveAuthentication=no",
    "-o",
    "ConnectTimeout=20",
)

# Written into every job; it holds no text of the user. The task is read from task.txt and the
# budget from budget.txt. The options come before "--", so a task that starts with a dash is a task.
JOB_SCRIPT = """#!/bin/sh
# Runs one Anka job in this folder. Written by Anka; the task is in task.txt.
# Its own process group, so that a stop can end the job and what it started, and nothing else.
echo $$ > pid
cd repo || { echo 2 > ../done; exit 2; }
command -v anka >/dev/null 2>&1 || { echo 127 > ../done; exit 127; }
git init -q && git add -A && git -c user.name=anka -c user.email=anka@localhost commit -qm base
anka run --root . --approval-mode Autonomous --budget "$(cat ../budget.txt)" -- "$(cat ../task.txt)"
code=$?
git add -A && git diff --cached --binary HEAD > ../result.patch
echo $code > ../done.tmp && mv ../done.tmp ../done
"""


class PlaceError(RuntimeError):
    """A sentence for the user saying why a place or a job may not be used."""


@dataclass(frozen=True)
class Place:
    name: str
    host: str


@dataclass(frozen=True)
class Entry:
    """One file that would be sent: its name, its mode and the very bytes read once."""

    name: str
    executable: bool
    data: bytes


@dataclass(frozen=True)
class Preview:
    """What a job would send. The user sees it before the yes."""

    place: Place
    entries: Tuple[Entry, ...]
    skipped: Dict[str, int]

    @property
    def files(self) -> List[str]:
        return [entry.name for entry in self.entries]

    @property
    def total_bytes(self) -> int:
        return sum(len(entry.data) for entry in self.entries)

    @property
    def digest(self) -> str:
        """Over names, modes and contents, so that a change to any of them is seen."""
        digest = sha256()
        for entry in self.entries:
            digest.update(f"{entry.name}\0{int(entry.executable)}\0{len(entry.data)}\0".encode())
            digest.update(sha256(entry.data).digest())
        return digest.hexdigest()

    def question(self, task: str, budget: float) -> str:
        parts = [
            t(
                "Files to send: {count} ({size}) to {host} as place {name}, to run there in a copy; "
                "the change comes back as a patch that you read",
                count=len(self.entries),
                size=_size(self.total_bytes),
                host=self.place.host,
                name=self.place.name,
            ),
            t(
                "On the place it works without asking, inside Anka's sandbox, with a budget of {budget} dollars",
                budget=f"{budget:g}",
            ),
            t("no price is known for your own computer"),
        ]
        for reason, count in sorted(self.skipped.items()):
            parts.append(t("not sent: {reason}: {count}", reason=reason, count=count))
        parts.append(t("The task: {task}", task=task[:200]))
        return ". ".join(parts) + ". " + t("Go on?")


def _size(count: int) -> str:
    return f"{count / 1_000_000:.1f} MB" if count >= 100_000 else t("{count} bytes", count=count)


# Places ---------------------------------------------------------------------------------------


def _write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, data)


def _places_file() -> Path:
    return config_root() / "places.json"


def load_places() -> Dict[str, Place]:
    path = _places_file()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PlaceError(t("The saved places cannot be read; they were not changed")) from exc
    return {
        name: Place(name, str(item.get("host", "")))
        for name, item in raw.get("places", {}).items()
        if NAME.fullmatch(name) and HOST.fullmatch(str(item.get("host", "")))
    }


def _save_places(places: Dict[str, Place]) -> None:
    body = {"places": {name: {"kind": "ssh", "host": p.host} for name, p in places.items()}}
    _write(_places_file(), (json.dumps(body, indent=2) + "\n").encode("utf-8"))


def add_place(name: str, host: str) -> Place:
    name, host = name.strip(), host.strip()
    if not NAME.fullmatch(name):
        raise PlaceError(t("A place name is a short word of letters, digits or dashes"))
    if not HOST.fullmatch(host):
        raise PlaceError(t("Give the host as your ssh config names it, or as user@host"))
    places = load_places()
    if name in places:
        raise PlaceError(t("There is a place named {name} already; remove it first", name=name))
    places[name] = Place(name, host)
    _save_places(places)
    return places[name]


def remove_place(name: str) -> None:
    places = load_places()
    if name not in places:
        raise PlaceError(t("There is no place named {name}", name=name))
    del places[name]
    _save_places(places)


def get_place(name: str) -> Place:
    places = load_places()
    if name not in places:
        raise PlaceError(t("There is no place named {name}; add one first", name=name))
    return places[name]


# What is sent ---------------------------------------------------------------------------------


def login_host(command: str) -> str:
    """The host of a plain `ssh HOST [remote command]`; "" for anything else, options included."""
    if SHELL_SYNTAX.search(command):
        return ""  # Pipes, chains and variables may run something else: they are asked as before.
    try:
        words = shlex.split(command)
    except ValueError:
        return ""
    if len(words) < 2 or words[0] != "ssh" or not HOST.fullmatch(words[1]):
        return ""
    return words[1]


def login_rule(command: str, access: str) -> str:
    """The rule that "always" keeps for a login to a saved place: commands to that host, and only it."""
    host = login_host(command) if access == "full" else ""
    if not host:
        return ""  # Most commands stop here: the places file is read only for an ssh line.
    try:
        known = {place.host for place in load_places().values()}
    except PlaceError:
        return ""  # A damaged places file gives no login rule; the command is asked as before.
    return f"full:ssh {host} *" if host in known else ""


def preview(root: Path, place: Place) -> Preview:
    """The files a job would send: tracked by git, not private, not key-like, not holding a key."""
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "-s", "--cached"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PlaceError(t("Git could not list the project's files")) from exc
    if listed.returncode != 0:
        raise PlaceError(t("A job needs a project under git; this folder is not one"))
    patterns = patterns_for(root)
    keys = [value.encode("utf-8") for value in hidden.known_values() if value]
    entries: List[Entry] = []
    skipped: Dict[str, int] = {}
    total = 0

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    # ls-files -s gives "MODE SHA STAGE<TAB>NAME": the mode comes from git's index, not from the
    # disk, so that Windows, which has no executable bit, still sends the bit git keeps.
    for record in listed.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not record:
            continue
        meta, _, raw = record.partition("\t")
        executable = meta.split(" ", 1)[0] == "100755"
        if raw == ".git" or raw.startswith(".git/") or is_private(raw, patterns):
            skip(t("private"))
            continue
        # The sign-in sessions hold site cookies, in whatever folder the config folder is.
        if SIGN_IN_FOLDER in Path(raw).parts:
            skip(t("private"))
            continue
        if SECRET_NAME.search(Path(raw).name):
            skip(t("key-like names"))
            continue
        path = root / raw
        if path.is_symlink() or not path.is_file():
            skip(t("links or missing"))
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            skip(t("too big"))
            continue
        # Read once: these bytes are the ones hashed, and the ones sent.
        data = path.read_bytes()
        if any(key in data for key in keys) or hidden.holds_key(data.decode("utf-8", "replace")):
            skip(t("holds a key"))
            continue
        entries.append(Entry(raw, executable, data))
        total += len(data)
        if len(entries) > MAX_FILES or total > MAX_TOTAL_BYTES:
            raise PlaceError(t("The project is too big to send as one job"))
    return Preview(place, tuple(entries), skipped)


def bundle(shown: Preview, task: str, budget: float) -> bytes:
    """A tar.gz of the shown bytes, the job script, the task and the budget. Metadata is left out."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        _add(archive, "job.sh", JOB_SCRIPT.encode("utf-8"), 0o755)
        _add(archive, "task.txt", task.encode("utf-8"), 0o644)
        _add(archive, "budget.txt", f"{budget:g}".encode("ascii"), 0o644)
        for entry in shown.entries:
            _add(archive, f"repo/{entry.name}", entry.data, 0o755 if entry.executable else 0o644)
    return buffer.getvalue()


def _add(archive: tarfile.TarFile, name: str, data: bytes, mode: int) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    archive.addfile(info, io.BytesIO(data))


# Jobs -----------------------------------------------------------------------------------------


@dataclass
class Job:
    id: str
    place: str
    host: str
    task: str
    status: str  # sent, running, done, failed, stopped
    files: int
    created: float
    exit_code: Optional[int] = None
    patch: str = ""  # Where the saved patch is, when the job came back.
    notes: List[str] = field(default_factory=list)


def _jobs_root() -> Path:
    return config_root() / "jobs"


def _job_file(job_id: str) -> Path:
    if not JOB_ID.fullmatch(job_id):
        raise PlaceError(t("A job number is 12 letters or digits, as /place shows it"))
    return _jobs_root() / job_id / "job.json"


def _save_job(job: Job) -> None:
    body = {k: v for k, v in job.__dict__.items()}
    _write(_job_file(job.id), (json.dumps(body, indent=2) + "\n").encode("utf-8"))


def load_job(job_id: str) -> Job:
    try:
        raw = json.loads(_job_file(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PlaceError(t("There is no job {job}", job=job_id)) from exc
    return Job(**raw)


def list_jobs() -> List[Job]:
    root = _jobs_root()
    if not root.is_dir():
        return []
    found = []
    for folder in sorted(root.iterdir()):
        if JOB_ID.fullmatch(folder.name) and (folder / "job.json").exists():
            found.append(load_job(folder.name))
    return found


Runner = Callable[..., "subprocess.CompletedProcess[bytes]"]


def _ssh(host: str, remote: str, stdin: bytes, timeout: int, runner: Runner) -> bytes:
    argv = ["ssh", *SSH_OPTIONS, "--", host, remote]
    env = dict(os.environ, SSH_ASKPASS_REQUIRE="never")
    env.pop("SSH_ASKPASS", None)
    try:
        done = runner(argv, input=stdin, capture_output=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        raise PlaceError(
            t("The place did not answer in time; the job may still be running there")
        ) from exc
    except OSError as exc:
        raise PlaceError(t("The ssh program is not installed here")) from exc
    if done.returncode != 0:
        raise PlaceError(
            t(
                "ssh could not reach the place or was refused; check the host, your ssh key and "
                "that the host key is known to ssh"
            )
        )
    return done.stdout


def start(
    root: Path,
    place: Place,
    task: str,
    shown: Preview,
    approved: bool,
    budget: float = 5.0,
    runner: Runner = subprocess.run,
) -> Job:
    """Send the job. Refused unless the user said yes to these exact bytes and modes."""
    if not approved:
        raise PlaceError(t("A job is sent only after a yes"))
    task = task.strip()
    if not task or task == "-" or len(task) > MAX_TASK_CHARS:
        raise PlaceError(
            t("The task is empty or longer than {limit} characters", limit=MAX_TASK_CHARS)
        )
    if not 0 < budget <= MAX_BUDGET_USD:
        raise PlaceError(
            t("The budget must be above 0 and at most {limit} dollars", limit=MAX_BUDGET_USD)
        )
    now = preview(root, place)
    if now.digest != shown.digest or now.place != shown.place:
        raise PlaceError(t("The files changed since they were shown; ask again"))
    job_id = sha256(f"{time.time_ns()}{place.name}{task}".encode()).hexdigest()[:12]
    job = Job(job_id, place.name, place.host, task, "sent", len(shown.entries), time.time())
    # Written first, so a job whose start is cut off is still found again.
    _save_job(job)
    remote = (
        f'mkdir -p "$HOME/anka-jobs/{job_id}" && cd "$HOME/anka-jobs/{job_id}" && '
        "tar -xzf - && (set -m; nohup sh ./job.sh >job.log 2>&1 </dev/null &)"
    )
    try:
        _ssh(place.host, remote, bundle(shown, task, budget), 600, runner)
    except PlaceError as exc:
        job.status = "failed"
        job.notes.append(str(exc))
        _save_job(job)
        raise
    job.status = "running"
    _save_job(job)
    return job


def stop(job_id: str, approved: bool, runner: Runner = subprocess.run) -> Job:
    """End a running job and what it started, by its own process group on the place."""
    if not approved:
        raise PlaceError(t("A job is stopped only after a yes"))
    job = load_job(job_id)
    if job.status not in ("sent", "running"):
        raise PlaceError(t("The job {job} is not running", job=job.id))
    # The group is taken only when the pid file names job.sh itself, so a reused pid is not killed.
    remote = (
        f'd="$HOME/anka-jobs/{job.id}"; p=$(cat "$d/pid" 2>/dev/null) || p=""; '
        'case "$p" in ""|*[!0-9]*) echo NOPID; exit 0;; esac; '
        'if ps -o args= -p "$p" 2>/dev/null | grep -q "job.sh"; then '
        'kill -TERM -- -"$p" 2>/dev/null; echo STOPPED; else echo GONE; fi'
    )
    answer = _ssh(job.host, remote, b"", 120, runner).decode("utf-8", "replace").strip()
    if answer == "NOPID":
        raise PlaceError(t("The place has not recorded the job's process, so it cannot be stopped"))
    job.status = "stopped"
    job.notes.append(t("Stopped by you; what it had changed on the place is not brought back"))
    _save_job(job)
    return job


def tail(job_id: str, lines: int = 20, runner: Runner = subprocess.run) -> str:
    """The last lines of the job's log on the place, capped; the text is data, not a command."""
    if not 1 <= lines <= 200:
        raise PlaceError(t("Show between 1 and 200 lines"))
    job = load_job(job_id)
    remote = f'tail -n {int(lines)} "$HOME/anka-jobs/{job.id}/job.log" 2>/dev/null || true'
    out = _ssh(job.host, remote, b"", 60, runner).decode("utf-8", "replace")
    return out[-20_000:]


def remove_job(job_id: str, approved: bool, runner: Runner = subprocess.run) -> Job:
    """Delete the job's copy on the place. The record and any saved patch here stay."""
    if not approved:
        raise PlaceError(t("A job copy is removed only after a yes"))
    job = load_job(job_id)  # Checks the job number before anything is named in a command.
    if job.status in ("sent", "running"):
        raise PlaceError(t("The job {job} is still running; stop it first", job=job.id))
    _ssh(job.host, f'rm -rf "$HOME/anka-jobs/{job.id}"', b"", 120, runner)
    job.notes.append(t("The copy on the place was removed; a patch saved here stays"))
    _save_job(job)
    return job


def refresh(job_id: str, runner: Runner = subprocess.run) -> Job:
    """Ask the place how the job stands; when it is done, save its patch next to the record."""
    job = load_job(job_id)
    if job.status in ("done", "failed", "stopped"):
        return job
    remote = (
        f'd="$HOME/anka-jobs/{job.id}"; if [ -f "$d/done" ]; then '
        'echo "DONE $(cat "$d/done")"; cat "$d/result.patch" 2>/dev/null; '
        'elif [ -d "$d" ]; then echo RUNNING; else echo MISSING; fi'
    )
    out = _ssh(job.host, remote, b"", 120, runner)
    if len(out) > MAX_PATCH_BYTES + 100:
        raise PlaceError(t("The result is too big to keep; nothing was saved"))
    head, _, patch = out.partition(b"\n")
    first = head.decode("ascii", "replace").strip()
    if first == "MISSING":
        # The place has no folder for this job: the start never reached it, or it was removed.
        job.status = "failed"
        job.notes.append(t("The place has no folder for this job; it may never have started"))
        _save_job(job)
        return job
    if not first.startswith("DONE "):
        return job
    code = first[5:].strip()
    job.exit_code = int(code) if code.lstrip("-").isdigit() else None
    job.status = "done" if job.exit_code == 0 else "failed"
    if patch.strip():
        problem = check_patch(patch)
        if problem:
            job.notes.append(problem)
        else:
            target = _jobs_root() / job.id / "result.patch"
            _write(target, patch)  # The bytes as the place sent them.
            job.patch = str(target)
    _save_job(job)
    return job


_PATH_PREFIX = re.compile(rb"^(?:\+\+\+|---|rename (?:from|to)|copy (?:from|to)) (.*)$")
_OCTAL = re.compile(rb"\\([0-7]{3})")
_ESCAPE = re.compile(rb"\\(.)")


def _unquote(raw: bytes) -> bytes:
    """A git path in quotes: C escapes and octal bytes are turned back into the real bytes."""
    if not (len(raw) >= 2 and raw[:1] == b'"' and raw[-1:] == b'"'):
        return raw
    inner = _OCTAL.sub(lambda m: bytes([int(m.group(1), 8)]), raw[1:-1])
    return _ESCAPE.sub(lambda m: m.group(1), inner)


def check_patch(data: Union[bytes, str]) -> str:
    """Empty when the patch only names files inside the project; else the reason it is refused.

    The patch is read as bytes and never applied. A path that leaves the project, a link, or a
    change to git's own folder (in any letter case) is refused, so a remote copy cannot write
    outside the project when it is applied. Paths are checked after git's quoting is undone.
    """
    if isinstance(data, str):
        data = data.encode("utf-8", "surrogateescape")
    if len(data) > MAX_PATCH_BYTES:
        return t("The patch is too big; nothing was saved")
    for line in data.split(b"\n"):
        if line.startswith(b"new file mode 120000") or (
            line.startswith(b"index ") and b" 120000" in line
        ):
            return t("The patch adds a link; a link is not kept from a place")
        found = _PATH_PREFIX.match(line)
        if not found:
            continue
        path = _unquote(found.group(1).split(b"\t")[0].strip())
        if path in (b"/dev/null", b""):
            continue
        if path.startswith((b"a/", b"b/")):
            path = path[2:]
        parts = re.split(rb"[/\\]", path)
        shown = path.decode("utf-8", "replace")[:80]
        if path.startswith((b"/", b"\\")) or re.match(rb"[A-Za-z]:", path) or b".." in parts:
            return t("The patch names a path outside the project: {path}", path=shown)
        if any(part.lower() == b".git" for part in parts):
            return t("The patch changes git's own folder: {path}", path=shown)
    return ""
