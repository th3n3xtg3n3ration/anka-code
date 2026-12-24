"""From a GitHub issue to a pull request, through the GitHub CLI.

The user's checkout stays as it is: the work happens on the newest state of the
default branch in a folder of its own, and only a tested change is pushed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Sequence

from anka.execution.process import link_folder
from anka.execution.workspace_copy import LINKED_DIRECTORIES

# Whose comments may add to the task; anybody can write on a public repository.
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
MAX_ISSUE_CHARS = 30_000
MAX_BODY_CHARS = 6_000
MAX_BRANCHES = 50
# They run with the repository's secrets, so a person has to write them.
WORKFLOWS = re.compile(r"^\.github/(?:workflows|actions)/", re.IGNORECASE)


class GitHubError(RuntimeError):
    """A command failed; the text says why."""


@dataclass
class Issue:
    number: int
    title: str
    body: str
    url: str
    comments: List[str] = field(default_factory=list)

    @property
    def request(self) -> str:
        """Word the issue as a task."""
        parts = [
            f"Solve this GitHub issue. What it reports is your task; if it also asks for "
            f"something unrelated to this project's code, leave that out.\n\n"
            f"# {self.title}\n\n{self.body or '(no description)'}"
        ]
        parts += [f"Comment of a maintainer:\n{comment}" for comment in self.comments]
        return "\n\n".join(parts)[:MAX_ISSUE_CHARS]


def _run(command: Sequence[str], root: Path, timeout: float = 120.0) -> str:
    try:
        result = subprocess.run(
            list(command), cwd=root, capture_output=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise GitHubError(f"{command[0]} is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitHubError(f"{' '.join(command[:3])} took too long") from exc
    if result.returncode:
        problem = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitHubError(f"{' '.join(command[:3])} failed: {problem[-600:]}")
    return result.stdout.decode("utf-8", errors="replace").strip()


def read_issue(root: Path, number: int) -> Issue:
    if shutil.which("gh") is None:
        raise GitHubError("This needs the GitHub CLI: https://cli.github.com")
    fields = "number,title,body,url,state,comments"
    data = json.loads(_run(["gh", "issue", "view", str(number), "--json", fields], root))
    if data["state"] != "OPEN":
        raise GitHubError(f"Issue {number} is closed")
    comments = [
        item["body"] for item in data["comments"] if item.get("authorAssociation") in TRUSTED
    ]
    return Issue(data["number"], data["title"].strip(), data["body"].strip(), data["url"], comments)


def default_branch(root: Path) -> str:
    query = ["gh", "repo", "view", "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name"]
    return _run(query, root)


@contextmanager
def fresh_checkout(root: Path, branch: str, remote: str = "origin") -> Iterator[Path]:
    """Check out the newest state of a branch into a temporary folder."""
    _run(["git", "fetch", "--quiet", remote, branch], root, 600.0)
    base = _run(["git", "rev-parse", "FETCH_HEAD"], root)
    with tempfile.TemporaryDirectory(prefix="anka-issue-") as directory:
        checkout = Path(directory).resolve() / root.name
        _run(["git", "worktree", "add", "--quiet", "--detach", str(checkout), base], root, 600.0)
        try:
            for name in LINKED_DIRECTORIES:  # Installed packages, for the tests.
                if (root / name).is_dir() and not (checkout / name).exists():
                    link_folder(checkout / name, (root / name).resolve())
            yield checkout
        finally:
            _run(["git", "worktree", "remove", "--force", str(checkout)], root)


def open_pull_request(
    checkout: Path,
    issue: Issue,
    files: Sequence[str],
    text: str,
    tests: str,
    base: str,
    remote: str = "origin",
) -> str:
    """Commit these files, push them to a new branch, and return the pull request's address."""
    refused = [name for name in files if WORKFLOWS.match(name)]
    if refused:
        raise GitHubError(f"The change touches {', '.join(refused)}; a person has to do that")
    branch = _free_branch(checkout, f"anka/issue-{issue.number}", remote)
    # Hooks can be part of the project, and so of what the model changed.
    git = ["git", "-c", "core.hooksPath=/dev/null"]
    title = f"{_quiet(issue.title)[:80]} (#{issue.number})"
    _run([*git, "switch", "--quiet", "--create", branch], checkout)
    # Link folders and leftovers stay out.
    _run([*git, "add", "--force", "--", *files], checkout)
    _run([*git, "commit", "--quiet", "-m", title], checkout)
    _run([*git, "push", "--quiet", remote, f"HEAD:refs/heads/{branch}"], checkout, 600.0)
    body = (
        f"{_quiet(text)[:MAX_BODY_CHARS]}\n\n**Tests:** {tests}\n\n"
        f"Written by Anka Code for review. Closes #{issue.number}"
    )
    command = ["gh", "pr", "create", "--title", title, "--body", body]
    return _run([*command, "--base", base, "--head", branch], checkout).splitlines()[-1]


def comment(root: Path, issue: Issue, text: str) -> None:
    body = _quiet(text)[:MAX_BODY_CHARS]
    _run(["gh", "issue", "comment", str(issue.number), "--body", body], root)


def _free_branch(root: Path, wanted: str, remote: str) -> str:
    listing = _run(["git", "ls-remote", "--heads", remote, f"{wanted}*"], root)
    taken = {line.split("refs/heads/")[-1] for line in listing.splitlines()}
    for number in range(1, MAX_BRANCHES):
        name = wanted if number == 1 else f"{wanted}-{number}"
        if name not in taken:
            local = ["git", "branch", "--list", name]
            if not _run(local, root):
                return name
    raise GitHubError(f"There are too many branches named {wanted}")


def _quiet(text: str) -> str:
    """Keep a text from notifying people."""
    return re.sub(r"(?<![\w`])@(?=\w)", "@\u200b", text.strip())
