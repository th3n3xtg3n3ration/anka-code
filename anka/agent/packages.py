# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""New packages are looked at before they are installed: look-alikes of well-known names, and
(only when the user chose "online") known holes from osv.dev.

Never says a package is safe. A name that cannot be read or checked is said so.
"""

from __future__ import annotations

import functools
import http.client
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from anka.agent.package_names import LISTS
from anka.agent.policy import take_apart
from anka.cli.language import t

OSV_URL = "https://api.osv.dev/v1/query"
OSV_SECONDS = 10  # For one name.
OSV_TOTAL_SECONDS = 60  # For all names of one check; the rest is then not checked.
OSV_AT_ONCE = 8
MAX_CHECKED = 300  # Lock files with more entries are cut short, and the report says so.
MALWARE = "MAL-"  # So osv.dev names what was made to do harm.
ECOSYSTEMS = ("PyPI", "npm", "crates.io", "Go", "RubyGems", "Packagist")

# Flags that take the next word as their value: that word is no package name.
VALUE_FLAGS = {
    "-r",
    "--requirement",
    "-c",
    "--constraint",
    "-e",
    "--editable",
    "-i",
    "--index-url",
    "--extra-index-url",
    "--registry",
    "--prefix",
    "-C",
    "--cwd",
    "--dir",
    "--tag",
    "--workspace",
    "--features",
    "--branch",
    "--rev",
    "-p",
    "--package",
}
# An install in a command that the shell rules cannot take apart; "git add" and "for i in" are none.
INSTALL_WORD = re.compile(
    r"\b(?:pip3?|pipx|uv|poetry|npm|pnpm|yarn|bun|cargo|go|gem|composer)\s[^;&|\n]*?"
    r"\b(?:install|add|get|require|i)\s"
)
INSTALLS = {
    "pip": ("install",),
    "pip3": ("install",),
    "pipx": ("install",),
    "uv": ("add",),
    "poetry": ("add",),
    "npm": ("install", "i", "add"),
    "pnpm": ("install", "i", "add"),
    "yarn": ("add",),
    "bun": ("add", "install", "i"),
    "cargo": ("add",),
    "go": ("get",),
    "gem": ("install",),
    "composer": ("require",),
}
# These fetch a package and run it at once: the first word that is no flag names it.
RUNS = {
    ("npx",): "npm",
    ("bunx",): "npm",
    ("npm", "exec"): "npm",
    ("pnpm", "dlx"): "npm",
    ("yarn", "dlx"): "npm",
    ("uvx",): "PyPI",
    ("pipx", "run"): "PyPI",
    ("uv", "tool", "run"): "PyPI",
    ("uv", "tool", "install"): "PyPI",
}
ECOSYSTEM_OF = {
    "pip": "PyPI",
    "pip3": "PyPI",
    "pipx": "PyPI",
    "uv": "PyPI",
    "poetry": "PyPI",
    "npm": "npm",
    "pnpm": "npm",
    "yarn": "npm",
    "bun": "npm",
    "cargo": "crates.io",
    "go": "Go",
    "gem": "RubyGems",
    "composer": "Packagist",
}


@dataclass(frozen=True)
class Install:
    ecosystem: str
    name: str  # As written, lower case: the name that the registry knows.
    version: str = ""  # Only an exact version; a range is left out.


@dataclass
class Hole:
    ident: str
    severity: str
    fixed: str
    short: str


@dataclass
class Review:
    """What a command or a manifest edit brings in, and what is said about it."""

    new: List[Install] = field(default_factory=list)
    similar: List[Tuple[Install, str]] = field(default_factory=list)
    holes: Dict[str, List[Hole]] = field(default_factory=dict)  # Key: "ecosystem name".
    unchecked: List[str] = field(default_factory=list)  # Names or reasons not checked.

    @property
    def alerts(self) -> bool:
        """Whether the user is asked whatever the rules allow. What was not checked is only said."""
        return bool(self.similar or self.holes)

    def refusal(self) -> str:
        """Why this is not installed when nobody is there to ask; empty when it may be."""
        bad = [
            f"{item.name} ({t('looks like {known}', known=known)})" for item, known in self.similar
        ]
        bad += [
            f"{key} ({hole.ident})"
            for key, holes in self.holes.items()
            for hole in holes
            if hole.ident.startswith(MALWARE)
        ]
        return _plain(", ".join(bad))

    def lines(self) -> List[str]:
        """The lines a question or a result shows, in the user's language."""
        out = []
        for install, known in self.similar:
            out.append(
                t(
                    "{name} looks like {known}: check the name before it is installed",
                    name=install.name,
                    known=known,
                )
            )
        for key, holes in self.holes.items():
            for hole in holes[:5]:
                if hole.ident.startswith(MALWARE):  # Made to do harm: refused, not a mere hole.
                    out.append(
                        t(
                            "{package} is known to be malware ({ident}): refused; remove it before the project runs",
                            package=key,
                            ident=hole.ident,
                        )
                    )
                    continue
                out.append(
                    t(
                        "Known hole in {package}: {ident} ({severity}). Fixed in: {fixed}. {short}",
                        package=key,
                        ident=hole.ident,
                        severity=hole.severity,
                        fixed=hole.fixed or "-",
                        short=hole.short,
                    )
                )
        for item in self.unchecked:
            out.append(t("Not checked: {what}", what=item))
        return [_plain(line) for line in out]


# Names -------------------------------------------------------------------


def _plain(text: object) -> str:
    """Text from a registry or a file, shown as plain words: no control characters, no escapes."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text))


def _same(name: str, ecosystem: str) -> str:
    """The name as its registry compares it: PyPI and crates.io take "-" and "_" for the same."""
    lower = name.lower()
    if ecosystem == "PyPI":
        return re.sub(r"[-_.]+", "-", lower)
    return lower.replace("_", "-") if ecosystem == "crates.io" else lower


def _squash(name: str) -> str:
    return re.sub(r"[-_.]", "", name.lower())


def _confusable(text: str) -> str:
    """Letters that look alike on screen, folded to one letter each."""
    return (
        text.replace("rn", "m")
        .replace("vv", "w")
        .replace("1", "l")
        .replace("i", "l")
        .replace("0", "o")
    )


def _one_edit(a: str, b: str) -> bool:
    """True when one letter is changed, added, removed or two neighbours swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1 :]


@functools.lru_cache(maxsize=None)
def _known(ecosystem: str) -> Tuple[Tuple[str, str], ...]:
    return tuple((word, _squash(word)) for word in LISTS.get(ecosystem, ()))


def similar_to(name: str, ecosystem: str) -> Optional[str]:
    """The well-known name that ``name`` looks like, or None: nothing is said about it then."""
    lower = name.lower()
    known = _known(ecosystem)
    if not known or _same(name, ecosystem) in {_same(word, ecosystem) for word, _ in known}:
        return None
    squash = _squash(lower)
    for word, key in known:
        if squash == key:
            return word  # Only "-", "_" or "." differ.
        if _confusable(squash) == _confusable(key):
            return word  # Look-alike letters, such as "1" for "l".
        if len(squash) >= 5 and _one_edit(squash, key):
            return word
        if len(key) >= 4 and any(
            squash == key + affix or squash == affix + key
            for affix in ("js", "py", "s", "python", "node")
        ):
            return word
    return None


# Commands ----------------------------------------------------------------


def _spec(ecosystem: str, word: str) -> Optional[Install]:
    """One package word of an install command: name and an exact version, if written so."""
    if (
        not word
        or word.startswith(("-", ".", "/", "~"))
        or "://" in word
        or word.startswith(("git+", "file:", "github:"))
    ):
        return None
    if ecosystem == "PyPI":
        found = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(?:===?\s*([^\s,;]+))?", word
        )
    elif ecosystem == "npm":
        found = re.match(r"^(@[^/@\s]+/[^@\s]+|[^@\s]+)(?:@([^\s]+))?$", word)
    else:
        found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._/-]*)(?:@([^\s]+))?$", word)
    if not found or ("/" in found.group(1) and ecosystem not in {"npm", "Packagist", "Go"}):
        return None
    raw = found.group(2) or ""
    version = raw if re.match(r"^\d", raw) else ""  # A range or a tag is not a version.
    return Install(ecosystem, found.group(1).lower(), version)


VARIABLE = re.compile(r"[$`*?]")


def installs(command: str) -> Tuple[List[Install], bool]:
    """The packages a command installs, and True when some of them cannot be read."""
    taken = take_apart(command)
    found: List[Install] = []
    unsure = False
    for words in taken.tried:
        run = _run_words(words)
        if run is not None:
            found.append(run)
            continue
        parsed = _install_words(words)
        if parsed is None:
            continue
        ecosystem, rest = parsed
        found += _names(ecosystem, rest)
        unsure = unsure or any(VARIABLE.search(word) for word in rest)
    unsure = unsure or bool(
        INSTALL_WORD.search(command) and (not taken.certain or (taken.hides and not found))
    )
    return found, unsure


def _install_words(words: Sequence[str]) -> Optional[Tuple[str, List[str]]]:
    """The ecosystem and the words after the install verb, if these words install packages."""
    if not words:
        return None
    program = PurePosixPath(words[0].replace("\\", "/")).name.lower()
    program = re.sub(r"\.exe$", "", program)
    rest = list(words[1:])
    if re.match(r"^python[\d.]*$", program) and rest[:2] == ["-m", "pip"]:
        program, rest = "pip", rest[2:]
    if program not in INSTALLS:
        return None
    if program == "uv" and rest[:1] == ["pip"]:
        rest = rest[1:]
    if not rest or rest[0] not in INSTALLS[program]:
        return None
    return ECOSYSTEM_OF[program], rest[1:]


def _run_words(words: Sequence[str]) -> Optional[Install]:
    """The package that a command such as npx fetches and runs."""
    if not words:
        return None
    program = re.sub(r"\.(exe|cmd)$", "", PurePosixPath(words[0].replace("\\", "/")).name.lower())
    for start, ecosystem in RUNS.items():
        if (program, *words[1 : len(start)]) == start:
            found = _names(ecosystem, words[len(start) :])
            return found[0] if found else None
    return None


def _names(ecosystem: str, rest: Sequence[str]) -> List[Install]:
    found: List[Install] = []
    skip = False
    for word in rest:
        if skip:
            skip = False
            continue
        if word in VALUE_FLAGS:
            skip = True
            continue
        spec = _spec(ecosystem, word)
        if spec is not None:
            found.append(spec)
    return found


# Known names of the project: they are not new ----------------------------

MANIFESTS = {
    "requirements": "PyPI",
    "pyproject": "PyPI",
    "package": "npm",
    "cargo": "crates.io",
    "go": "Go",
}


def _manifest_kind(relative: str) -> Optional[str]:
    name = PurePosixPath(relative.replace("\\", "/")).name.lower()
    if re.match(r"^requirements[\w.-]*\.txt$", name):
        return "requirements"
    if name in {"pyproject.toml", "package.json", "cargo.toml", "go.mod"}:
        return {
            "pyproject.toml": "pyproject",
            "package.json": "package",
            "cargo.toml": "cargo",
            "go.mod": "go",
        }[name]
    return None


def declared(relative: str, text: str) -> Set[Tuple[str, str]]:
    """The (ecosystem, name) pairs a manifest or lock file declares; empty for other files."""
    kind = _manifest_kind(relative)
    out: Set[Tuple[str, str]] = set()
    if kind == "requirements":
        for line in text.splitlines():
            spec = _spec("PyPI", line.split("#")[0].strip().split(" ")[0])
            if spec:
                out.add((spec.ecosystem, _same(spec.name, spec.ecosystem)))
    elif kind == "pyproject":
        for word in re.findall(r"[\"']([A-Za-z0-9][A-Za-z0-9._-]*)", text):
            out.add(("PyPI", _same(word, "PyPI")))
    elif kind == "package":
        try:
            data = json.loads(text)
        except ValueError:
            return out
        for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            listed = data.get(key) if isinstance(data, dict) else None
            for word in listed if isinstance(listed, dict) else ():
                out.add(("npm", word.lower()))
    elif kind == "cargo":
        for word in re.findall(r"^([A-Za-z0-9_-]+)\s*=", text, re.M):
            out.add(("crates.io", _same(word, "crates.io")))
    elif kind == "go":
        for word in re.findall(r"^\s*(?:require\s+)?(\S+)\s+v\d", text, re.M):
            out.add(("Go", word.lower()))
    return out


LOCKS = {
    "poetry.lock": "PyPI",
    "uv.lock": "PyPI",
    "cargo.lock": "crates.io",
    "package-lock.json": "npm",
}


def _texts(root: Path) -> List[Tuple[str, str]]:
    """The manifests and lock files of a folder, by name; no other file is opened."""
    out: List[Tuple[str, str]] = []
    for path in sorted(root.glob("*")):
        name = path.name.lower()
        if name not in LOCKS and _manifest_kind(name) is None:
            continue
        try:
            if path.is_file() and path.stat().st_size <= 5_000_000:
                out.append((name, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out


def lock_entries(root: Path) -> List[Install]:
    """Packages with versions in the lock files and pinned requirements of a project folder."""
    return _locked(_texts(root))


def _locked(texts: Sequence[Tuple[str, str]]) -> List[Install]:
    out: List[Install] = []
    for name, text in texts:
        if name == "package-lock.json":
            try:
                data = json.loads(text)
            except ValueError:
                continue
            entries = data.get("packages") if isinstance(data, dict) else None
            for key, info in entries.items() if isinstance(entries, dict) else ():
                if "node_modules/" in key and isinstance(info, dict) and not info.get("link"):
                    package = str(info.get("name") or key.rsplit("node_modules/", 1)[1]).lower()
                    out.append(Install("npm", package, str(info.get("version", ""))))
        elif name in LOCKS:
            for block in re.split(r"^\[\[package\]\]\s*$", text, flags=re.M)[1:]:
                found = re.search(r'^name = "([^"]+)"', block, re.M)
                version = re.search(r'^version = "([^"]+)"', block, re.M)
                if found:
                    number = version.group(1) if version else ""
                    out.append(Install(LOCKS[name], found.group(1).lower(), number))
        elif _manifest_kind(name) == "requirements":
            for line in text.splitlines():
                spec = _spec("PyPI", line.split("#")[0].strip().split(" ")[0])
                if spec:
                    out.append(spec)
    return list(dict.fromkeys(out))


def project_names(root: Path) -> Set[Tuple[str, str]]:
    """Names the project already has in its manifests and lock files: those are not new."""
    texts = _texts(root)
    known = {(item.ecosystem, _same(item.name, item.ecosystem)) for item in _locked(texts)}
    for name, text in texts:
        known |= declared(name, text)
    return known


# Look-alikes and holes ---------------------------------------------------


def review_names(
    found: Iterable[Install], known: Set[Tuple[str, str]], unclear: bool = False
) -> Review:
    review = Review()
    for install in found:
        if (install.ecosystem, _same(install.name, install.ecosystem)) in known:
            continue
        review.new.append(install)
        near = similar_to(install.name, install.ecosystem)
        if near:
            review.similar.append((install, near))
    if unclear:
        review.unchecked.append(t("some names of this command cannot be read"))
    return review


def review_command(command: str, root: Path) -> Optional[Review]:
    """Look at the packages a command installs; None when it installs none."""
    found, unsure = installs(command)
    if not found and not unsure:
        return None
    review = review_names(found, project_names(root), unclear=unsure)
    return review if review.new or review.unchecked else None


def review_manifest(relative: str, before: str, after: str, root: Path) -> Optional[Review]:
    """Look at the names a manifest edit adds; None when it adds none."""
    if _manifest_kind(relative) is None:
        return None
    added = declared(relative, after) - declared(relative, before)
    if not added:
        return None
    # The file on disk is still the one before the edit. A new file that is a copy of what the
    # project has elsewhere brings nothing new either.
    known = project_names(root)
    found = [Install(eco, name) for eco, name in sorted(added)]
    review = review_names(found, known)
    return review if review.similar else None  # Only a look-alike is asked about from a manifest.


def _osv(ecosystem: str, name: str, version: str, url: str) -> List[dict]:
    body: Dict[str, object] = {"package": {"name": name, "ecosystem": ecosystem}}
    if version:
        body["version"] = version
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=OSV_SECONDS) as answer:  # noqa: S310
        data = json.loads(answer.read(2_000_000).decode("utf-8", errors="replace"))
    vulns = data.get("vulns") if isinstance(data, dict) else None
    return vulns if isinstance(vulns, list) else []


def _hole(vuln: dict) -> Hole:
    fixed: List[str] = []
    for affected in vuln.get("affected") or []:
        for item in (affected.get("ranges") or []) if isinstance(affected, dict) else []:
            for event in item.get("events") or []:
                if isinstance(event, dict) and event.get("fixed"):
                    fixed.append(str(event["fixed"]))
    info = vuln.get("database_specific") if isinstance(vuln.get("database_specific"), dict) else {}
    severity = str(info.get("severity") or "unknown")
    summary = " ".join(str(vuln.get("summary") or vuln.get("details") or "").split())
    return Hole(
        _plain(vuln.get("id", "?")),
        _plain(severity),
        _plain(", ".join(fixed[:3])),
        _plain(summary[:120]),
    )


def _still_open(vuln: dict) -> bool:
    """Whether a hole can be in the newest version, which an install without a version gets.

    osv.dev then lists every hole the package ever had; those with a fix are not news.
    """
    if str(vuln.get("id", "")).startswith(MALWARE):
        return True
    for affected in vuln.get("affected") or []:
        for item in (affected.get("ranges") or []) if isinstance(affected, dict) else []:
            events = [event for event in item.get("events") or [] if isinstance(event, dict)]
            if events and not any("fixed" in event or "last_affected" in event for event in events):
                return True
    return False


def check_online(
    found: Iterable[Install], url: Optional[str] = None
) -> Tuple[Dict[str, List[Hole]], List[str]]:
    """Ask osv.dev for each name and version: sends only those. Blocking; run it in a thread.

    Returns the holes by "ecosystem name", and the names that could not be checked. A failed
    request is "not checked", never "no holes".
    """
    url = url or OSV_URL
    deadline = time.monotonic() + OSV_TOTAL_SECONDS
    items = list(dict.fromkeys(found))

    def ask(install: Install) -> Optional[List[Hole]]:
        """The holes of one package; None when it could not be checked."""
        if time.monotonic() > deadline or install.ecosystem not in ECOSYSTEMS:
            return None
        try:
            found = _osv(install.ecosystem, install.name, install.version, url)
            vulns = [vuln for vuln in found if isinstance(vuln, dict)]
            return [_hole(vuln) for vuln in vulns if install.version or _still_open(vuln)]
        except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
            return None

    with ThreadPoolExecutor(max_workers=OSV_AT_ONCE) as pool:
        answers = list(pool.map(ask, items[:MAX_CHECKED]))
    holes: Dict[str, List[Hole]] = {}
    unchecked: List[str] = []
    for install, answer in zip(items, answers):
        key = f"{install.ecosystem} {install.name} {install.version}".rstrip()
        if answer is None:
            unchecked.append(key)
        elif answer:
            holes[key] = sorted(answer, key=lambda hole: not hole.ident.startswith(MALWARE))
    if len(items) > MAX_CHECKED:
        unchecked.append(t("{count} more packages", count=len(items) - MAX_CHECKED))
    return holes, unchecked


def check_review(review: Review, url: Optional[str] = None) -> Review:
    """Add the osv.dev answers for the new names of a review made offline."""
    holes, unchecked = check_online(review.new, url)
    review.holes.update(holes)
    review.unchecked.extend(unchecked)
    return review
