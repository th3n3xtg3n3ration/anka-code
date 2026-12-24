"""How each language runs its tests, without network and without the user's home folder.

Downloaded packages are read from where the language keeps them. What it builds
goes to a cache of its own for each project, so only the first run is slow.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

BUILT = {"target", "build", "bin", "obj", "node_modules", "vendor", "venv"}
MAX_CACHE_BYTES = 3 * 1024 * 1024 * 1024
UNUSED_DAYS = 30
# What the tools say when a package would have to be downloaded first.
NOT_DOWNLOADED = re.compile(
    r"offline mode and the artifact|module lookup disabled by GOPROXY=off"
    r"|you may wish to retry without (?:the offline flag|`?--offline)|when `?--offline"
    r"|Could not find .* in (?:any of the sources|locally installed gems)"
)
MAX_SOURCE_BYTES = 1_000_000


@dataclass(frozen=True)
class TestCommand:
    __test__ = False  # Not a test class, whatever pytest thinks of the name.

    label: str
    argv: List[str]


def find_test_commands(project: Path) -> List[TestCommand]:
    """Return how to test the languages that need no configuration; Python and npm have their own."""
    found = []
    if (project / "go.mod").is_file() and _any(project, "_test.go"):
        found.append(("go", "go test ./..."))
    if (project / "Cargo.toml").is_file() and _any(project, ".rs", r"#\[(?:\w+::)*test\b"):
        found.append(("cargo", "cargo test --offline --quiet"))
    if (project / "pom.xml").is_file() and (project / "src" / "test").is_dir():
        found.append(("mvn", "mvn -o -q -B test"))
    if (project / "spec").is_dir() and (project / "Gemfile").is_file():
        found.append(("bundle", "bundle exec rspec"))
    elif (project / "test").is_dir() and (project / "Rakefile").is_file():
        found.append(("rake", "rake test"))
    return [TestCommand(text, text.split()) for tool, text in found if shutil.which(tool)]


def make_test_command(project: Path) -> Optional[TestCommand]:
    """Return "make test" for projects that are tested in no other known way."""
    for name in ("GNUmakefile", "makefile", "Makefile"):
        try:
            text = (project / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if re.search(r"^test[ \t]*:(?!=)", text, re.MULTILINE) and shutil.which("make"):
            return TestCommand("make test", ["make", "test"])
        return None
    return None


def build_environment(
    root: Path, project: Optional[Path] = None
) -> Tuple[Dict[str, str], List[Path]]:
    """Return variables and writable folders that this project's build tools need.

    ``project`` is what ``root`` is a copy of; both share what was built.
    """
    home = Path.home()
    env: Dict[str, str] = {}
    cache = _cache_folder(project or root)
    if (root / "go.mod").is_file():
        modules = os.environ.get("GOMODCACHE") or str(
            Path((os.environ.get("GOPATH") or str(home / "go")).split(os.pathsep)[0]) / "pkg/mod"
        )
        env.update(GOMODCACHE=modules, GOCACHE=str(cache / "go"))
        env.update(GOPROXY="off", GOTOOLCHAIN="local", GOTELEMETRY="off")
        env["GOFLAGS"] = "-buildvcs=false"  # The copy has a history of its own.
    if (root / "Cargo.toml").is_file():
        env["CARGO_HOME"] = os.environ.get("CARGO_HOME") or str(home / ".cargo")
        env["RUSTUP_HOME"] = os.environ.get("RUSTUP_HOME") or str(home / ".rustup")
        env.update(CARGO_TARGET_DIR=str(cache / "cargo"), CARGO_NET_OFFLINE="true")
    if (root / "pom.xml").is_file():
        env["MAVEN_OPTS"] = f"-Dmaven.repo.local={home / '.m2' / 'repository'}"
    if not {"GOCACHE", "CARGO_TARGET_DIR"} & set(env):
        return env, []
    _prepare(cache)
    return env, [cache]


def _cache_folder(root: Path) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "anka" / "builds"
    return base / hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]


def _prepare(cache: Path) -> None:
    """Make the folder, once a day dropping it when too large, and others when unused."""
    stamp = cache / "used"
    now = time.time()
    try:
        if stamp.exists() and now - stamp.stat().st_mtime < 86_400:
            return
        if cache.exists() and _size(cache) > MAX_CACHE_BYTES:
            shutil.rmtree(cache, ignore_errors=True)
        cache.mkdir(parents=True, exist_ok=True)
        stamp.touch()
        for other in cache.parent.iterdir():
            used = other / "used"
            if used.exists() and now - used.stat().st_mtime > UNUSED_DAYS * 86_400:
                shutil.rmtree(other, ignore_errors=True)
    except OSError:
        cache.mkdir(parents=True, exist_ok=True)


def _size(folder: Path) -> int:
    total = 0
    for place, _directories, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(place, name)).st_size
            except OSError:
                continue
    return total


def _any(project: Path, ending: str, pattern: str = "") -> bool:
    """Is there a file with this ending, and with this text in it?"""
    for path in _files(project):
        if not path.name.endswith(ending):
            continue
        if not pattern:
            return True
        try:
            if path.stat().st_size <= MAX_SOURCE_BYTES and re.search(
                pattern, path.read_text(encoding="utf-8", errors="replace")
            ):
                return True
        except OSError:
            continue
    return False


def _files(project: Path) -> Iterator[Path]:
    for folder, directories, names in os.walk(project):
        directories[:] = [
            name for name in directories if not name.startswith(".") and name not in BUILT
        ]
        for name in names:
            yield Path(folder) / name
