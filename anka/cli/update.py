# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka update`, and the daily look for a newer version.

The look is the only request Anka makes without being asked. It goes to one fixed address,
carries nothing about the user or the project, and only a version number is kept from it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple
from urllib.parse import urlsplit

from rich.console import Console
from rich.markup import escape

import anka
from anka.cli.config.manager import ConfigManager
from anka.cli.language import t
from anka.cli.ui.style import printable
from anka.workspace import atomic_write, config_root

PACKAGE = "anka-code"
# The repository that pyproject.toml and install.sh name. It is fixed here, because what a
# setting, a variable, or installed metadata says could be changed by a project.
REPOSITORY = "https://github.com/th3n3xtg3n3ration/anka-code"
RELEASES = REPOSITORY.replace("//github.com/", "//api.github.com/repos/") + "/releases?per_page=20"
DAY_SECONDS = 24 * 60 * 60
# For each step of the connection, and for the whole answer.
TIMEOUT_SECONDS = 3.0
DEADLINE_SECONDS = 6.0
MAX_ANSWER_BYTES = 1_000_000
MAX_FILE_BYTES = 10_000
MAX_RELEASES = 100
VERSION = re.compile(r"v?(\d{1,6}(?:\.\d{1,6}){0,3})")
SHOWN_VERSION = re.compile(r"[\w.+!-]{1,40}")
TOOLS = {"uv": "uv", "pipx": "pipx", "installer": "install.sh", "venv": "pip"}

Version = Tuple[int, ...]


def _numbers(text: object) -> Optional[List[int]]:
    if not isinstance(text, str):
        return None
    match = VERSION.fullmatch(text)
    return [int(part) for part in match.group(1).split(".")] if match else None


def parse_version(text: object) -> Optional[Version]:
    """Read "v1.2.3" as numbers to compare; a pre-release or other text is no version."""
    numbers = _numbers(text)
    if numbers is None:
        return None
    while len(numbers) > 1 and numbers[-1] == 0:  # 1.2 is 1.2.0.
        numbers.pop()
    return tuple(numbers)


def _plain(text: object) -> str:
    """A version rebuilt from its numbers, so that no other character gets any further."""
    numbers = _numbers(text)
    return ".".join(str(number) for number in numbers) if numbers else ""


def _nothing(_text: str) -> int:
    return 0


def _loaded(text: str) -> Any:
    """Parse JSON from outside. Numbers are not needed, and a very long one takes seconds."""
    try:
        return json.loads(text, parse_int=_nothing, parse_float=_nothing, parse_constant=_nothing)
    except (ValueError, RecursionError):
        return None


# Asking -------------------------------------------------------------


class _SameServer(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to the server that was asked, over the same protocol."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if (new.scheme, new.netloc) != (old.scheme, old.netloc):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(request: urllib.request.Request) -> Any:
    return urllib.request.build_opener(_SameServer()).open(request, timeout=TIMEOUT_SECONDS)


def newest_release() -> Optional[str]:
    """Ask the public list of releases for the highest version; None when that fails."""
    # Everything that is sent: this address and these two headers, plus what HTTP itself needs.
    request = urllib.request.Request(
        RELEASES, headers={"Accept": "application/vnd.github+json", "User-Agent": "Anka"}
    )
    deadline = time.monotonic() + DEADLINE_SECONDS
    answer = bytearray()
    try:
        with _open(request) as response:
            while True:
                piece = response.read1(65_536)
                if not piece:
                    break
                answer += piece
                if len(answer) > MAX_ANSWER_BYTES or time.monotonic() > deadline:
                    return None
        return _highest(answer.decode("utf-8"))
    except (OSError, ValueError, HTTPException):
        return None


def _highest(text: str) -> Optional[str]:
    """Find the highest published version in an answer of any shape."""
    releases = _loaded(text)
    if not isinstance(releases, list):
        return None
    best: Tuple[Version, str] = ((), "")
    for release in releases[:MAX_RELEASES]:
        if not isinstance(release, dict):
            continue
        # Only what is marked as neither a draft nor a pre-release counts.
        if release.get("draft", False) is not False:
            continue
        if release.get("prerelease", False) is not False:
            continue
        found = parse_version(release.get("tag_name"))
        if found is not None and found > best[0]:
            best = (found, _plain(release.get("tag_name")))
    return best[1] or None


# Remembering --------------------------------------------------------


def _state_path() -> Path:
    return config_root() / "update-check.json"


def _remembered() -> Tuple[float, str]:
    """When the list was last asked, and the newest version it named."""
    try:
        with open(_state_path(), "rb") as source:
            state = _loaded(source.read(MAX_FILE_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return 0.0, ""
    if not isinstance(state, dict):
        return 0.0, ""
    asked = state.get("asked")
    when = float(asked) if isinstance(asked, str) and re.fullmatch(r"\d{1,12}", asked) else 0.0
    return when, _plain(state.get("latest"))


def _told() -> str:
    """The newest version the console has already said is out, so it says it once."""
    try:
        with open(_state_path(), "rb") as source:
            state = _loaded(source.read(MAX_FILE_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return ""
    return _plain(state.get("told")) if isinstance(state, dict) else ""


def _remember(asked: float, latest: str, told: str = "") -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # The time as text, because numbers are not read back.
    state = {"asked": str(int(asked)), "latest": latest}
    if told or _told():
        state["told"] = told or _told()
    atomic_write(path, json.dumps(state).encode("utf-8"))


# The notice ---------------------------------------------------------


def _under_pytest() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def _at_terminal() -> bool:
    return sys.stdout.isatty()


def personal_setting() -> bool:
    """`update_check` from the user's own settings, never from a project's."""
    return ConfigManager(workspace_path=config_root()).load_config().update_check


def wanted(setting: bool) -> bool:
    """Whether Anka may look for a newer version, and say so, without being asked."""
    return setting and not os.environ.get("ANKA_NO_UPDATE_CHECK") and not _under_pytest()


def _news(latest: str) -> str:
    new, old = parse_version(latest), parse_version(anka.__version__)
    if new is None or old is None or new <= old:
        return ""
    return t(
        "Anka Code {new} is out, you have {old}: anka update", new=latest, old=anka.__version__
    )


def notice(setting: bool) -> str:
    """One line about a newer version that an earlier look found, or nothing."""
    return _news(_remembered()[1]) if wanted(setting) else ""


def window_line(setting: bool) -> str:
    """The newer version for the window's quiet line, or nothing once the user said Later to it."""
    if not wanted(setting):
        return ""
    latest = _remembered()[1]
    if not _news(latest) or latest == _told():
        return ""
    return latest


def later() -> None:
    """Let the window's line go for the newer version that it shows, until a newer one is found."""
    latest = _remembered()[1]
    if latest:
        _remember(_remembered()[0], latest, told=latest)


def notice_once(setting: bool) -> str:
    """The same line, but only the first time for each newer version; then it is told."""
    if not wanted(setting):
        return ""
    latest = _remembered()[1]
    text = _news(latest)
    if not text or latest == _told():
        return ""
    _remember(_remembered()[0], latest, told=latest)
    return text


def look_in_background(setting: bool, window: bool = False) -> Optional[threading.Thread]:
    """Ask the list of releases at most once a day, without making anyone wait."""
    # Without a terminal nobody would read the notice; the desktop window is where it is read.
    if not wanted(setting) or not (window or _at_terminal()):
        return None
    thread = threading.Thread(target=_look, name="anka-update-check", daemon=True)
    thread.start()
    return thread


def _look() -> None:
    try:
        now = time.time()
        asked, latest = _remembered()
        if 0 <= now - asked < DAY_SECONDS:
            return
        # Noted first: a list that does not answer is not asked again at every start, and
        # where nothing can be noted, nothing is asked.
        _remember(now, latest)
        found = newest_release()
        if found:
            _remember(now, found)
    except Exception:  # Nothing here is worth disturbing the console for.
        pass


# Updating -----------------------------------------------------------


@dataclass(frozen=True)
class Installation:
    """How this Anka got onto the computer, and the command that renews it."""

    kind: str  # uv, pipx, installer, venv, editable, or unknown
    command: Tuple[str, ...]
    # Only where the way and the source are certain; otherwise the command is just shown.
    runs: bool = False


def _site_folders() -> List[Path]:
    import sysconfig

    return [Path(sysconfig.get_path(name)).resolve() for name in ("purelib", "platlib")]


def _own_metadata(folders: List[Path]) -> Any:
    """The installed package of this environment, never one that the current folder offers."""
    from importlib import metadata

    for found in metadata.distributions(path=[str(folder) for folder in folders]):
        if re.sub(r"[-_.]+", "-", found.metadata["Name"] or "").lower() == PACKAGE:
            return found
    return None


def _source(found: Any) -> Tuple[str, bool]:
    """What the installation was made from, for pip, and whether it is an editable checkout."""
    try:
        text = found.read_text("direct_url.json")
    except (OSError, ValueError):
        return "", False
    if text is None:
        return PACKAGE, False  # From a package index.
    direct = _loaded(text[:MAX_FILE_BYTES])
    if not isinstance(direct, dict):
        return "", False
    place = direct.get("dir_info")
    if isinstance(place, dict) and place.get("editable") is True:
        return "", True
    url, vcs = direct.get("url"), direct.get("vcs_info")
    if not isinstance(url, str) or not isinstance(vcs, dict) or vcs.get("vcs") != "git":
        return "", False
    revision = vcs.get("requested_revision")
    try:
        secret = urlsplit(url).password
    except ValueError:
        return "", False
    # A password would be shown and logged; odd characters mean it is not what pip wrote.
    if secret or not re.fullmatch(r"[\w.+:/@~%=-]+", url):
        return "", False
    if revision is None:
        return f"git+{url}", False
    if not isinstance(revision, str) or not re.fullmatch(r"\w[\w./+-]*", revision):
        return "", False
    return f"git+{url}@{revision}", False


def _tool(name: str) -> Optional[str]:
    """Find uv or pipx, leaving out folders of the PATH that depend on where you stand."""
    folders = [part for part in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(part)]
    found = shutil.which(name, path=os.pathsep.join(folders))
    # Windows also looks in the current folder, and says so with a relative path.
    return found if found and os.path.isabs(found) else None


def _has_pip() -> bool:
    return importlib.util.find_spec("pip") is not None


def _installer_folder() -> Path:
    """The folder install.sh makes when neither uv nor pipx is there."""
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(data) / PACKAGE).resolve()


def find_installation() -> Installation:
    """Tell from this Python's own folders how Anka was installed."""
    folders = _site_folders()
    package = Path(anka.__file__).resolve().parent
    found = _own_metadata(folders)
    source, editable = _source(found) if found is not None else ("", False)
    if editable or not any(folder in package.parents for folder in folders):
        root = package.parent
        return Installation(
            "editable", ("git", "-C", str(root), "pull") if (root / ".git").exists() else ()
        )
    prefix = Path(sys.prefix)
    for kind, mark, arguments in (
        ("uv", "uv-receipt.toml", ("tool", "upgrade", PACKAGE)),
        ("pipx", "pipx_metadata.json", ("upgrade", PACKAGE)),
    ):
        if found is not None and (prefix / mark).is_file():
            program = _tool(kind)
            return Installation(kind, (program or kind, *arguments), runs=program is not None)
    # -I keeps a pip.py of the current folder, and PYTHONPATH, out of it.
    pip = (sys.executable, "-I", "-m", "pip", "install", "--upgrade")
    if not source:
        return Installation("unknown", (*pip, f"git+{REPOSITORY}.git"))
    if sys.prefix == sys.base_prefix or not _has_pip():
        return Installation("unknown", (*pip, source))
    kind = "installer" if prefix.resolve() == _installer_folder() else "venv"
    return Installation(kind, (*pip, source), runs=True)


def _installed_version() -> str:
    """Ask the program on the disk, which may be newer than the one that is running."""
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-c", "import anka; print(anka.__version__)"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(Path.home()),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    version = done.stdout.strip()
    return version if SHOWN_VERSION.fullmatch(version) else ""


def _show_command(console: Console, command: Tuple[str, ...]) -> None:
    line = printable(" ".join(shlex.quote(part) for part in command))
    console.print(f"  {line}", markup=False, highlight=False, soft_wrap=True)


def check(console: Console) -> int:
    """Say whether a newer version exists, and change nothing."""
    latest = newest_release()
    if latest is None:
        problem = t("Could not ask for the newest version. Try again later.")
        console.print(f"[yellow]{escape(problem)}[/yellow]")
        return 1
    try:
        _remember(time.time(), latest)  # Asked today, so the console need not ask again.
    except OSError:
        pass
    if parse_version(anka.__version__) is None:
        text = t("The newest release is {new}; this is {old}", new=latest, old=anka.__version__)
    else:
        text = _news(latest) or t(
            "You have the newest version: {version}", version=anka.__version__
        )
    console.print(escape(text), highlight=False)
    return 0


def _refresh_entry() -> None:
    """A start entry of the window is rewritten to start the new program. Nothing is added."""
    from anka.desktop import start

    try:
        start.refresh(start.program_path(), Path.home(), sys.platform)
    except (OSError, ValueError):
        pass  # The entry is a convenience: a failure here does not undo the update.


def update(
    console: Console,
    run: Optional[Callable[..., Any]] = None,
    installed_version: Optional[Callable[[], str]] = None,
    refresh_entry: Optional[Callable[[], None]] = None,
) -> int:
    """Renew Anka the way it was installed, or say how where that is not certain."""
    how, old = find_installation(), anka.__version__
    if not how.runs:
        if how.kind == "editable":
            folder = printable(str(Path(anka.__file__).resolve().parent.parent))
            text = t(
                "This is a development checkout in {folder}, so nothing was changed.",
                folder=folder,
            )
            if how.command:
                text += " " + t("To update it:")
        elif how.kind in TOOLS:
            text = t(
                "{tool} installed this Anka, but is not on your PATH, so nothing was changed. "
                "To update it:",
                tool=TOOLS[how.kind],
            )
        else:
            text = t(
                "Could not tell how this Anka was installed, so nothing was changed. "
                "If pip installed it, this updates it:"
            )
        console.print(escape(text), highlight=False)
        if how.command:
            _show_command(console, how.command)
        return 0
    text = t("Installed with {tool}. Updating with:", tool=TOOLS[how.kind])
    console.print(f"[dim]{escape(text)}[/dim]", highlight=False)
    _show_command(console, how.command)
    try:
        # From the home folder, so that nothing in the current project is read or started.
        start = run or subprocess.run
        code = start(list(how.command), cwd=str(Path.home()), check=False).returncode
    except OSError:
        code = 127
    new = (installed_version or _installed_version)() or old
    if code != 0:
        problem = t(
            "The update did not work (exit code {code}). You have {version}.",
            code=code,
            version=new,
        )
        console.print(f"[red]{escape(problem)}[/red]", highlight=False)
        return 1
    (refresh_entry or _refresh_entry)()
    if new == old:
        text = t("Still {version}: where it was installed from has nothing newer.", version=old)
        console.print(escape(text), highlight=False)
        return 0
    text = t("Updated: {old} → {new}", old=old, new=new)
    console.print(f"[green]✓ {escape(text)}[/green]", highlight=False)
    return 0
