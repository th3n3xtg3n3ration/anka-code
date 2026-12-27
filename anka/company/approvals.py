# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Changes in a named folder wait for a signed yes of a named person.

The folders come from the computer's and the company's rules (``approve:``, each with ``folder``
and ``people``) and from the project's own ``.anka/approvals.yml``, which may only add folders.
The people are names in the ``allowed_signers`` of the system folder; nobody else can approve.

A change is identified by its digest: the hash of every changed file's path and content. An
approval is a file ``.anka/approvals/<digest>-<n>.sig`` made by ``ssh-keygen -Y sign`` with the
person's own key. A changed file changes the digest, so an old yes covers nothing new. The gate
runs in front of every pull request, so no door (console, queue, ``anka run``, editor) passes it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from anka.agent.notes import looks_secret
from anka.cli.language import t
from anka.company import rules
from anka.company.rules import FolderRule, RulesError
from anka.workspace import atomic_write

PROJECT_FILE = ".anka/approvals.yml"
STORE = ".anka/approvals"
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_FILES = 500
MAX_BYTES = 8 * 1024 * 1024


class ApprovalError(RuntimeError):
    """The approval rules cannot be used, or a change is not approved; the message says why."""


class ProjectApprovals(BaseModel):
    """The project's file: only folders to add. Anything else in it is refused."""

    model_config = ConfigDict(extra="forbid")

    approve: List[FolderRule] = Field(default_factory=list, max_length=50)


def project_rules(root: Path) -> List[FolderRule]:
    """The folders the project adds; a broken file refuses the change rather than skipping it."""
    path = root / PROJECT_FILE
    if os.path.islink(path) or os.path.islink(path.parent):
        raise ApprovalError(
            t("{file} is a link; Anka reads only a file of the folder", file=PROJECT_FILE)
        )
    if not path.is_file():
        return []
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return ProjectApprovals.model_validate(raw).approve
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise ApprovalError(
            t(
                "{file} is not valid: {problem}",
                file=PROJECT_FILE,
                problem=" ".join(str(exc).split())[:300],
            )
        ) from None


def folders_for(root: Path) -> List[FolderRule]:
    """Every folder rule in use: the computer's and the company's first, then the project's."""
    try:
        layers, _notes = rules.layers_for_run()
    except RulesError as exc:
        raise ApprovalError(str(exc)) from exc
    found: List[FolderRule] = []
    for layer in layers:
        found += layer.rules.approve
    return found + project_rules(root)


def _canon(name: str) -> str:
    """The form a name is compared in: slashes, no ``./``, one Unicode form, and no case."""
    text = unicodedata.normalize("NFC", name.replace("\\", "/"))
    while text.startswith("./"):
        text = text[2:]
    return text.casefold()


def _covers(folder: str, path: str) -> bool:
    if folder == ".":
        return True
    rule, name = _canon(folder), _canon(path)
    return name == rule or name.startswith(rule + "/")


def _git(root: Path, *args: str) -> bytes:
    """Run git in the project; a project that is not a repository refuses the change."""
    git = shutil.which("git")
    if not git:
        raise ApprovalError(t("git is not installed, so the change cannot be read"))
    try:
        done = subprocess.run(
            [git, "-C", str(root), *args], capture_output=True, timeout=120, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ApprovalError(t("git could not read the change")) from None
    if done.returncode != 0:
        raise ApprovalError(t("the change is not in a git repository, so it cannot be checked"))
    return done.stdout


def identity(root: Path) -> str:
    """Which project this is: its remote's owner and name, or else its first commit."""
    # Without a remote, git says so with an error: that is the case of the first commit.
    done = subprocess.run(
        ["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, check=False
    )
    remote = done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""
    if remote:
        tail = remote.rstrip("/").removesuffix(".git").replace(":", "/").split("/")
        return "remote:" + "/".join(tail[-2:]).casefold()
    first = _git(root, "rev-list", "--max-parents=0", "HEAD").decode().split()
    return "commit:" + (first[0] if first else "")


def changed_paths(root: Path) -> List[str]:
    """Every path that git sees as changed, with a rename as a delete and an add; links not followed."""
    out = _git(root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    names = []
    for entry in out.split(b"\0"):
        if len(entry) > 3:
            name = entry[3:].decode("utf-8", "surrogateescape")
            # Anka's own folder holds the yes and the pending diff; they are not part of a change.
            if not name.startswith(STORE + "/"):
                names.append(name)
    return names


def _base_token(root: Path, name: str) -> str:
    """The blob and mode that HEAD has for the name, or "-" when HEAD has no such file."""
    listed = _git(root, "ls-tree", "-z", "HEAD", "--", name).split(b"\0")
    for entry in listed:
        if entry:
            meta = entry.split(b"\t", 1)[0].decode().split()
            return f"{meta[0]}:{meta[2]}"
    return "-"


def _now_token(path: Path) -> str:
    """What the disk holds for the name. A link is its target text; it is never followed."""
    if os.path.islink(path):
        return "L:" + os.readlink(path)
    if not os.path.lexists(path):
        return "-"
    if path.is_dir():
        return "D"
    mode = "x" if path.stat().st_mode & 0o111 else "-"
    return f"F{mode}:" + hashlib.sha256(path.read_bytes()).hexdigest()


def change_digest(root: Path, paths: Iterable[str]) -> str:
    """One hash of the change: the project, each file's base and its state now, in name order.

    ``root`` is the checkout of the change; its base is HEAD. A yes covers this digest only.
    """
    names = sorted({p.replace("\\", "/") for p in paths})
    if len(names) > MAX_FILES:
        raise ApprovalError(t("a change has more than {count} files", count=MAX_FILES))
    base = root.resolve()
    digest = hashlib.sha256(b"anka-change-2\n")
    digest.update(identity(base).encode("utf-8") + b"\n")
    total = 0
    for name in names:
        if name.startswith("/") or ".." in name.split("/"):
            raise ApprovalError(t("{file} lies outside the project", file=name))
        path = base / name
        if path.is_file() and not os.path.islink(path):
            total += path.stat().st_size
            if total > MAX_BYTES:
                raise ApprovalError(t("the change is too large to check for an approval"))
        line = f"{name}\0{_base_token(base, name)}\0{_now_token(path)}\n"
        digest.update(line.encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def needed(root: Path, paths: Sequence[str]) -> List[FolderRule]:
    """The folder rules that a change touches, each once."""
    names = [p.replace("\\", "/") for p in paths]
    hit: List[FolderRule] = []
    for rule in folders_for(root):
        if any(_covers(rule.folder, name) for name in names) and rule not in hit:
            hit.append(rule)
    return hit


def _tool() -> Optional[str]:
    return shutil.which("ssh-keygen")


def _listed(signers: Path) -> List[str]:
    try:
        lines = signers.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        raise ApprovalError(t("allowed_signers cannot be read")) from None
    return [line.split()[0] for line in lines if line.strip() and not line.startswith("#")]


def _signers() -> Path:
    """The trusted allowed_signers of the system folder; its problems refuse the change."""
    folder = rules.machine_folder()
    problem = rules.folder_problem(folder) if folder.exists() else "no system folder"
    path = folder / rules.SIGNERS_FILE
    if problem or not path.is_file():
        raise ApprovalError(
            t("Approvals need the allowed_signers of the system folder")
            + (t(", and it cannot be used: {problem}", problem=problem) if problem else "")
        )
    problem = rules.file_problem(path)
    if problem:
        raise ApprovalError(t("allowed_signers cannot be used: {problem}", problem=problem))
    return path


def _verified_by(
    digest: str, sig: Path, signers: Path, people: Iterable[str], runner: Callable = subprocess.run
) -> bool:
    """True when one of ``people`` made ``sig`` for exactly this digest, checked by ssh-keygen."""
    tool = _tool()
    if not tool:
        raise ApprovalError(t("ssh-keygen is not installed, so approvals cannot be checked"))
    listed = set(_listed(signers))
    for person in people:
        if person not in listed:
            continue
        result = runner(
            [tool, "-Y", "verify", "-f", str(signers), "-I", person, "-n", rules.SIGNING_NAMESPACE,
             "-s", str(sig)],
            input=digest.encode("ascii"),
            capture_output=True,
            timeout=30,
        )  # fmt: skip
        if result.returncode == 0:
            return True
    return False


def approvals_for(root: Path, digest: str) -> List[Path]:
    store = root / STORE
    if not store.is_dir() or os.path.islink(store):
        return []
    return sorted(p for p in store.glob(f"{digest}-*.sig") if p.is_file() and not p.is_symlink())


class Gate:
    """The answer for one change: the folders it touches, and which of them lack a yes."""

    def __init__(self, digest: str, touched: List[FolderRule], missing: List[FolderRule]) -> None:
        self.digest = digest
        self.touched = touched
        self.missing = missing

    @property
    def ok(self) -> bool:
        return not self.missing


def check(
    root: Path,
    paths: Sequence[str],
    content: Optional[Path] = None,
    runner: Callable = subprocess.run,
) -> Gate:
    """Whether every folder the change touches has a yes of one of its people for this digest.

    ``root`` holds the rules and the approvals; ``content`` (the checkout of the change) holds the
    changed files. The digest is read from ``content``.
    """
    # Everything git sees as changed counts: a rename, a deletion or a mode is a change too.
    paths = sorted({*paths, *changed_paths(content or root)})
    touched = needed(root, paths)
    digest = change_digest(content or root, paths) if touched else ""
    if not touched:
        return Gate("", [], [])
    signers = _signers()
    missing: List[FolderRule] = []
    stored = approvals_for(root, digest)
    for rule in touched:
        if not any(_verified_by(digest, sig, signers, rule.people, runner) for sig in stored):
            missing.append(rule)
    return Gate(digest, touched, missing)


def _need(rule: FolderRule) -> str:
    people = ", ".join(rule.people)
    return t("Changes in {folder} need a yes from: {people}", folder=rule.folder, people=people)


def refusal(gate: Gate, paths: Sequence[str]) -> str:
    """The sentence that shows the change and asks for the yes; nothing is pushed while it stands."""
    lines = [_need(rule) for rule in gate.missing]
    lines.append(t("Files: {files}", files=", ".join(sorted(set(paths)))))
    lines.append(t("Change digest: {digest}", digest=gate.digest))
    lines.append(t("Approve with: anka approve {digest} --key KEY_FILE", digest=gate.digest))
    return "\n".join(lines)


PENDING = "pending"
MAX_SHOWN = 400_000


def _shown_diff(base: Path, names: Sequence[str]) -> str:
    """The guarded files' changes as text. Lines that look like a secret are hidden."""
    parts: List[str] = []
    for name in names:
        diff = _git(base, "diff", "--no-ext-diff", "HEAD", "--", name).decode("utf-8", "replace")
        if not diff.strip() and os.path.isfile(base / name) and not os.path.islink(base / name):
            text = (base / name).read_bytes().decode("utf-8", "replace")
            diff = "".join(f"+{line}\n" for line in text.splitlines())  # A new file.
        if not diff.strip():
            diff = t("(the file is removed or has no text to show)") + "\n"
        parts.append(f"== {name}\n{diff}")
    lines = "\n".join(parts).splitlines()
    shown = [t("[hidden]") if looks_secret(line) else line for line in lines]
    return "\n".join(shown)[:MAX_SHOWN]


def require(
    root: Path,
    paths: Sequence[str],
    content: Optional[Path] = None,
    runner: Callable = subprocess.run,
) -> None:
    """Raise ApprovalError with the refusal when a folder of the change lacks its yes.

    The guarded diff is kept beside the approvals, so that `anka approve` can show it first.
    """
    gate = check(root, paths, content, runner)
    if gate.ok:
        return
    names = sorted(
        {
            p
            for p in [*paths, *changed_paths(content or root)]
            if any(_covers(rule.folder, p) for rule in gate.touched)
        }
    )
    store = root / STORE / PENDING
    store.mkdir(parents=True, exist_ok=True)
    atomic_write(store / f"{gate.digest}.txt", _shown_diff(content or root, names).encode("utf-8"))
    raise ApprovalError(refusal(gate, paths))


def review(root: Path, digest: str) -> str:
    """The guarded diff waiting for this digest, or a sentence saying there is none."""
    if not DIGEST.fullmatch(digest):
        raise ApprovalError(t("the change digest is 64 letters and figures, as Anka shows it"))
    path = root / STORE / PENDING / f"{digest}.txt"
    if not path.is_file() or os.path.islink(path):
        return t("No change is waiting with this digest; ask Anka to open the pull request again.")
    return path.read_text(encoding="utf-8")


def sign(root: Path, digest: str, key: Path) -> Path:
    """Make the yes for ``digest`` with the person's own key, and keep it when a listed person made it.

    The key file is only read by ssh-keygen; it is never copied. Nothing is written when no
    listed person verifies the signature.
    """
    if not DIGEST.fullmatch(digest):
        raise ApprovalError(t("the change digest is 64 letters and figures, as Anka shows it"))
    tool = _tool()
    if not tool:
        raise ApprovalError(t("ssh-keygen is not installed, so the approval cannot be made"))
    if not key.is_file():
        raise ApprovalError(t("no key file at {path}", path=str(key)))
    signers = _signers()
    people = sorted({p for rule in folders_for(root) for p in rule.people})
    with tempfile.TemporaryDirectory(prefix="anka-approve-") as directory:
        data = Path(directory) / "digest.txt"
        data.write_bytes(digest.encode("ascii"))
        result = subprocess.run(
            [tool, "-Y", "sign", "-f", str(key), "-n", rules.SIGNING_NAMESPACE, str(data)],
            capture_output=True,
            timeout=120,
        )
        made = Path(str(data) + ".sig")
        if result.returncode != 0 or not made.is_file():
            raise ApprovalError(t("ssh-keygen could not sign with that key file"))
        if not _verified_by(digest, made, signers, people):
            raise ApprovalError(t("that key is not listed for any folder with approval rules"))
        store = root / STORE
        store.mkdir(parents=True, exist_ok=True)
        name = f"{digest}-{hashlib.sha256(made.read_bytes()).hexdigest()[:16]}.sig"
        target = store / name
        atomic_write(target, made.read_bytes())
        return target


def describe(root: Path) -> List[str]:
    """Plain lines for `anka company status`: the folders that need a yes, and by whom."""
    try:
        found = folders_for(root)
    except ApprovalError as exc:
        return [str(exc)]
    return [_need(rule) for rule in found]
