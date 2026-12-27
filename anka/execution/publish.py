# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Live web pages on GitHub Pages, from a folder the user names, after a yes.

The folder's files are read once and shown with the address before the yes. The page goes to a
new branch, gh-pages, of a repository the user names; a branch that is already there is never
overwritten (the push is not forced), and if the site cannot be switched on the branch is taken
back. The record of a page is written only after the site is live. Taking a page down switches the
site off and removes the branch, after a yes. Everything runs through the user's own git and gh,
which hold the sign-in; Anka keeps no token.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from anka.agent import hidden
from anka.agent.outside import SECRET_NAME
from anka.cli.language import t
from anka.company import approvals
from anka.company import rules as company_rules
from anka.workspace import atomic_write, config_root

REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
PAGE_ID = re.compile(r"[0-9a-f]{12}")
MAX_FILES = 500
MAX_TOTAL_BYTES = 20_000_000
MAX_FILE_BYTES = 5_000_000
SKIPPED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}

Runner = Callable[..., "subprocess.CompletedProcess[bytes]"]


class PublishError(RuntimeError):
    """A sentence for the user saying why a page may not be published."""


@dataclass(frozen=True)
class Site:
    folder: str
    files: Tuple[Tuple[str, bytes], ...]
    skipped: Dict[str, int]

    @property
    def total_bytes(self) -> int:
        return sum(len(data) for _name, data in self.files)

    @property
    def digest(self) -> str:
        digest = sha256()
        for name, data in self.files:
            digest.update(f"{name}\0{len(data)}\0".encode("utf-8", "surrogateescape"))
            digest.update(sha256(data).digest())
        return digest.hexdigest()

    def question(self, repo: str) -> str:
        parts = [
            t(
                "Publish {count} files ({size}) as a live page of {repo}, on the branch gh-pages",
                count=len(self.files),
                size=f"{self.total_bytes / 1000:.0f} KB",
                repo=repo,
            ),
            t("anyone on the internet can read it until it is taken down"),
        ]
        for reason, count in sorted(self.skipped.items()):
            parts.append(t("not sent: {reason}: {count}", reason=reason, count=count))
        return ". ".join(parts) + ". " + t("Go on?")


def survey(folder: Path) -> Site:
    """The files of the folder, read once. Links, keys, key-like names and git's folder are left out."""
    if not folder.is_dir() or folder.is_symlink():
        raise PublishError(t("That is not a folder, or it is a link"))
    root = folder.resolve()
    keys = [value.encode("utf-8") for value in hidden.known_values() if value]
    files: List[Tuple[str, bytes]] = []
    skipped: Dict[str, int] = {}
    total = 0

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs if d not in SKIPPED_DIRS and not (Path(current) / d).is_symlink()
        )
        for name in sorted(names):
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file():
                skip(t("links or missing"))
                continue
            if SECRET_NAME.search(name):
                skip(t("key-like names"))
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                skip(t("too big"))
                continue
            data = path.read_bytes()
            if any(key in data for key in keys) or hidden.holds_key(
                data.decode("utf-8", "replace")
            ):
                skip(t("holds a key"))
                continue
            files.append((rel, data))
            total += len(data)
            if len(files) > MAX_FILES or total > MAX_TOTAL_BYTES:
                raise PublishError(t("The folder is too big for one page"))
    if not any(name == "index.html" for name, _data in files):
        raise PublishError(t("The folder needs an index.html at its top"))
    return Site(str(root), tuple(sorted(files)), skipped)


def _page_file() -> Path:
    return config_root() / "pages.json"


def load_pages() -> Dict[str, dict]:
    path = _page_file()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("pages", {})
    except (OSError, ValueError) as exc:
        raise PublishError(t("The saved pages cannot be read; they were not changed")) from exc


def _save_pages(pages: Dict[str, dict]) -> None:
    _page_file().parent.mkdir(parents=True, exist_ok=True)
    atomic_write(_page_file(), (json.dumps({"pages": pages}, indent=2) + "\n").encode("utf-8"))


def _address(repo: str) -> str:
    owner, name = repo.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"


def _call(argv: Sequence[str], runner: Runner, cwd: Optional[str] = None) -> Tuple[int, str, str]:
    """Run one git or gh command; its exit code and its error text. The user's own sign-in is used."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1")
    try:
        done = runner(list(argv), capture_output=True, env=env, cwd=cwd, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PublishError(t("{program} could not be run here", program=argv[0])) from exc
    return (
        done.returncode,
        (done.stdout or b"").decode("utf-8", "replace"),
        (done.stderr or b"").decode("utf-8", "replace"),
    )


def _run(argv: Sequence[str], runner: Runner, cwd: Optional[str] = None) -> None:
    code, _out, _err = _call(argv, runner, cwd)
    if code != 0:
        raise PublishError(t("{program} failed; nothing was left published", program=argv[0]))


# The git settings of the user are not used: no signing, no hooks of theirs, no global ignore file.
# Files are added with -f, and the count of committed files must be the count shown.
_GIT_SAFE = [
    "-c",
    "commit.gpgsign=false",
    "-c",
    "user.name=anka",
    "-c",
    "user.email=anka@localhost",
]


def publish(
    site: Site,
    repo: str,
    approved: bool,
    shown_digest: str,
    runner: Runner = subprocess.run,
    approvals_root: Optional[Path] = None,
) -> dict:
    """Put the shown files on a new gh-pages branch of the repository and switch the site on."""
    denied = company_rules.denied_here("publish")
    if denied:  # A rule that names publishing: nothing is pushed, whatever the user answers.
        raise PublishError(denied)
    if not approved:
        raise PublishError(t("A page is published only after a yes"))
    if not REPO.fullmatch(repo):
        raise PublishError(t("Name the repository as owner/name"))
    if site.digest != shown_digest:
        raise PublishError(t("The files changed since they were shown; ask again"))
    if approvals_root is not None:
        # A page that holds a folder with approval rules waits for the same yes as a pull request.
        names = _project_names(approvals_root, site)
        if names:
            try:
                approvals.require(approvals_root, names)
            except approvals.ApprovalError as exc:
                raise PublishError(str(exc)) from exc
    page_id = sha256(f"{time.time_ns()}{repo}".encode()).hexdigest()[:12]
    remote = f"https://github.com/{repo}.git"
    with (
        tempfile.TemporaryDirectory(prefix="anka-hooks-") as hooks,
        tempfile.TemporaryDirectory(prefix="anka-page-") as work,
    ):
        for name, data in site.files:
            target = Path(work) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)  # The very bytes that were hashed.
        _run(["git", "init", "-q"], runner, cwd=work)
        _run(["git", "add", "-A", "-f"], runner, cwd=work)
        _code, listed, _err = _call(["git", "ls-files"], runner, cwd=work)
        count = len([line for line in listed.splitlines() if line.strip()])
        if count != len(site.files):
            raise PublishError(t("Not every shown file would be published; nothing was published"))
        _run(
            ["git", *_GIT_SAFE, "-c", f"core.hooksPath={hooks}", "commit", "-qm", "page"],
            runner,
            cwd=work,
        )
        # No force: a branch that exists already is refused, not overwritten.
        _run(["git", "push", remote, "HEAD:refs/heads/gh-pages"], runner, cwd=work)
        try:
            _run(
                [
                    "gh",
                    "api",
                    "--method",
                    "POST",
                    f"repos/{repo}/pages",
                    "-f",
                    "source[branch]=gh-pages",
                    "-f",
                    "source[path]=/",
                ],
                runner,
            )
        except PublishError:
            if not _delete_branch(remote, runner, work):
                raise PublishError(
                    t(
                        "The site could not be switched on, and the branch gh-pages is still on {repo}; "
                        "remove it on GitHub",
                        repo=repo,
                    )
                ) from None
            raise
    record = {
        "id": page_id,
        "repo": repo,
        "url": _address(repo),
        "files": len(site.files),
        "created": time.time(),
        "state": "live",
        "notes": [],
    }
    pages = load_pages()
    pages[page_id] = record
    _save_pages(pages)  # Written only now that the site is live.
    return record


def _project_names(root: Path, site: Site) -> List[str]:
    """The page's files as paths of the project; none when the folder is outside the project."""
    base = root.resolve()
    folder = Path(site.folder).resolve()
    if not folder.is_relative_to(base):
        return []
    prefix = folder.relative_to(base).as_posix()
    return [f"{prefix}/{name}" if prefix != "." else name for name, _data in site.files]


def _delete_branch(remote: str, runner: Runner, cwd: str) -> bool:
    """Remove the gh-pages branch. True when it is gone, also when it was gone already."""
    code, _out, err = _call(
        ["git", "push", remote, "--delete", "refs/heads/gh-pages"], runner, cwd=cwd
    )
    if code == 0 or "remote ref does not exist" in err:
        return True
    return False


def _site_off(repo: str, runner: Runner) -> bool:
    """Switch the site off. True when it is off, also when it was off already (a 404 from gh)."""
    code, _out, err = _call(["gh", "api", "--method", "DELETE", f"repos/{repo}/pages"], runner)
    return code == 0 or "404" in err


def take_down(page_id: str, approved: bool, runner: Runner = subprocess.run) -> dict:
    """Switch the site off and remove its branch, after a yes. Repeatable: what is done stays done."""
    if not approved:
        raise PublishError(t("A page is taken down only after a yes"))
    if not PAGE_ID.fullmatch(page_id):
        raise PublishError(t("A page number is 12 letters or digits, as /publish list shows it"))
    pages = load_pages()
    if page_id not in pages:
        raise PublishError(t("There is no page {page}", page=page_id))
    record = pages[page_id]
    repo = record["repo"]
    if not REPO.fullmatch(repo):
        raise PublishError(t("The saved page has a bad repository name; it was not changed"))
    with tempfile.TemporaryDirectory(prefix="anka-down-") as work:
        _run(["git", "init", "-q"], runner, cwd=work)
        site_off = _site_off(repo, runner)
        branch_gone = _delete_branch(f"https://github.com/{repo}.git", runner, work)
    if site_off and branch_gone:
        record["state"] = "down"
        record["notes"] = []
        pages[page_id] = record
        _save_pages(pages)
        return record
    left = []
    if not site_off:
        left.append(t("the site is still on"))
    if not branch_gone:
        left.append(t("the branch gh-pages is still there"))
    record["state"] = "site off" if site_off else "live"
    record["notes"] = [", ".join(left)]
    pages[page_id] = record
    _save_pages(pages)
    raise PublishError(
        t(
            "The page is not fully taken down: {left}. Run /publish down {page} again.",
            left=", ".join(left),
            page=page_id,
        )
    )
