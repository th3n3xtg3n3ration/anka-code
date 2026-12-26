# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How each language runs its tests, without network and without the user's home folder.

Downloaded packages are read from where the language keeps them. What it builds
goes to a cache of its own for each project, so only the first run is slow.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Pattern, Tuple

BUILT = {"target", "build", "bin", "obj", "node_modules", "vendor", "venv"}
MAX_CACHE_BYTES = 3 * 1024 * 1024 * 1024
UNUSED_DAYS = 30
# All projects together; above it the ones not used for the longest time go first.
MAX_ALL_CACHES_BYTES = 6 * 1024 * 1024 * 1024
# The stamp is renewed once a day, so a younger one may belong to a run under way.
IN_USE_SECONDS = 2 * 86_400
# What the tools say when a package would have to be downloaded first.
NOT_DOWNLOADED = re.compile(
    r"offline mode and the artifact|module lookup disabled by GOPROXY=off"
    r"|you may wish to retry without (?:the offline flag|`?--offline)|when `?--offline"
    r"|Could not find .* in (?:any of the sources|locally installed gems)"
)
GRADLE_MISSING = re.compile(
    r"No cached (?:version of|resource) .* available for offline mode"
    r"|^Plugin \[id: .*\] was not found in any of the following sources"
    r"|^Downloading https?://\S*gradle-\S+\.zip",  # Gradle itself, by its wrapper.
    re.MULTILINE,
)
SWIFT_MISSING = re.compile(
    r"error: Failed to clone repository |error: failed downloading |error: Git command '"
    r"|Couldn.t fetch updates from remote repositories"
)
# Other failures that say nothing about a change, and what to tell the user.
Obstacles = Tuple[Tuple[Pattern[str], str], ...]
SIMULATOR: Obstacles = (
    (
        re.compile(r"no such module '(?:UIKit|WatchKit|CarPlay|ActivityKit)'"),
        "the Swift package is only for iPhone or similar devices; its tests need a simulator",
    ),
)
SWIFT_OBSTACLES: Obstacles = (
    (
        # The copy is called "project"; what is missing there is the change's own mistake.
        re.compile(r"error: .*the package at '(?!\S*/project/)[^']*' cannot be accessed"),
        "the Swift package needs a folder outside the project",
    ),
)
GRADLE_OBSTACLES: Obstacles = (
    (
        re.compile(r"Timeout waiting to lock "),
        "another Gradle run was using the same cache",
    ),
)
NOTHING_RAN = "the test command ran no tests"
# Both kinds of Swift tests. Without a test library, "swift test" succeeds and runs nothing.
SWIFT_RAN = re.compile(r"Test run with [1-9]\d* tests? |Executed [1-9]\d* tests?, ")
SWIFT_NO_TESTS = re.compile(r"^error: no tests found", re.MULTILINE)
# ":test" or ":app:jvmTest" alone in its line; "NO-SOURCE" would follow if there are no tests.
GRADLE_RAN = re.compile(
    r"^> Task (?::[\w.-]+)*:(?:test|\w+Test)(?: FROM-CACHE| UP-TO-DATE)?$", re.MULTILINE
)
GRADLE_NO_TESTS = re.compile(r"[Tt]ask 'test' not found in ")
GRADLE_TESTS = re.compile(r"(?:^|/)src/(?:test|\w+Test)/.+\.(?:java|kt|groovy|scala)$")
GRADLE_FILES = tuple(
    name + ending for name in ("build.gradle", "settings.gradle") for ending in ("", ".kts")
)
ANDROID = r"\bcom\.android\.(?:application|library|test|tools\.build)\b"
# These scripts run inside the sandbox, so they cannot damage what they link to.
#
# Gradle has to write into its folder. It gets one of its own, in which downloaded versions
# are links; downloaded packages are read through GRADLE_RO_DEP_CACHE. Two runs cannot share
# it, because Gradle asks for locks over a network that each sandbox has for itself.
GRADLE = """\
own=$GRADLE_USER_HOME
mkdir -p "$own/wrapper/dists" || exit
if command -v flock >/dev/null; then exec 9>"$own/anka.lock"; flock 9; fi
cat > "$own/gradle.properties" <<'END'
org.gradle.daemon=false
org.gradle.vfs.watch=false
org.gradle.logging.level=lifecycle
kotlin.compiler.execution.strategy=in-process
END
for path in "$ANKA_GRADLE"/wrapper/dists/*/*/* "$ANKA_GRADLE"/init.* "$ANKA_GRADLE"/jdks; do
  link=$own${path#"$ANKA_GRADLE"}
  case "$path" in *.lck|*.part|*.zip) continue;; esac
  if [ -e "$path" ] && ! [ -e "$link" ]; then
    mkdir -p "${link%/*}" && ln -sfn "$path" "$link"
  fi
done
if [ -f gradlew ]; then
  [ -x gradlew ] || chmod +x gradlew
  set -- ./gradlew "$@"
else
  set -- gradle "$@"
fi
exec "$@"
"""
# "swift build" keeps packages in the project's .build, which Git ignores and the copy lacks.
SWIFT = """\
if [ -n "$ANKA_SWIFT_PACKAGES" ]; then
  mkdir -p "$SWIFTPM_BUILD_DIR" || exit
  for name in checkouts repositories registry artifacts prebuilts; do
    if [ -e "$ANKA_SWIFT_PACKAGES/$name" ]; then
      ln -sfn "$ANKA_SWIFT_PACKAGES/$name" "$SWIFTPM_BUILD_DIR/$name"
    fi
  done
  cp "$ANKA_SWIFT_PACKAGES/workspace-state.json" "$SWIFTPM_BUILD_DIR/"
fi
# The newer build system of Swift on Linux insists on writing to /tmp, whatever TMPDIR says.
[ "$(uname)" = Linux ] && set -- --build-system native
exec swift test "$@" --disable-sandbox --disable-dependency-cache \\
  --scratch-path "$SWIFTPM_BUILD_DIR" \\
  --cache-path "$ANKA_SWIFT/cache" --config-path "$ANKA_SWIFT/config" \\
  --security-path "$ANKA_SWIFT/security"
"""
MAX_SOURCE_BYTES = 1_000_000


@dataclass(frozen=True)
class TestCommand:
    __test__ = False  # Not a test class, whatever pytest thinks of the name.

    label: str
    argv: List[str]
    # What the output shows when tests ran, for tools that also succeed without any.
    ran: Optional[Pattern[str]] = None
    # What a failing tool says when there are no tests.
    no_tests: Optional[Pattern[str]] = None
    # What this tool says when packages are not there, or something else keeps it from testing.
    # Not looked for in what other tools print, where it could be part of a real failure.
    missing: Optional[Pattern[str]] = None
    obstacles: Obstacles = ()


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
    commands = [TestCommand(text, text.split()) for tool, text in found if shutil.which(tool)]
    if _is_swift(project) and shutil.which("swift") and _obstacle_swift() is None:
        argv = ["/bin/sh", "-c", SWIFT]
        obstacles = SWIFT_OBSTACLES + (SIMULATOR if _needs_simulator(project) else ())
        commands.append(
            TestCommand("swift test", argv, SWIFT_RAN, SWIFT_NO_TESTS, SWIFT_MISSING, obstacles)
        )
    # Projects with both files are the same project twice.
    maven = any(item.argv[0] == "mvn" for item in commands)
    if not maven and _is_gradle(project) and _obstacle_gradle(project) is None:
        wrapper = (project / "gradlew").is_file()
        if wrapper or shutil.which("gradle"):
            options = ["--offline", "--no-daemon", "--console=plain", "test"]
            label = f"{'./gradlew' if wrapper else 'gradle'} --offline test"
            argv = ["/bin/sh", "-c", GRADLE, "sh", *options]
            commands.append(
                TestCommand(
                    label, argv, GRADLE_RAN, GRADLE_NO_TESTS, GRADLE_MISSING, GRADLE_OBSTACLES
                )
            )
    return commands


def why_untested(project: Path) -> Optional[str]:
    """Say why a project has tests, but no command that could run them here."""
    if _is_swift(project) and shutil.which("swift"):
        return _obstacle_swift()
    if _is_gradle(project):
        return _obstacle_gradle(project)
    if not _local_connections() and _any(project, "proj", r"Microsoft\.NET\.Test\.Sdk"):
        return "the tests of .NET need local connections, which the macOS sandbox does not allow"
    return None


def _local_connections() -> bool:
    """On Linux the sandbox has a network of its own; on a Mac it has none at all."""
    return sys.platform != "darwin"


def _manifest(project: Path) -> str:
    try:
        return (project / "Package.swift").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _is_swift(project: Path) -> bool:
    return ".testTarget(" in _manifest(project)


def _needs_simulator(project: Path) -> bool:
    """Whether the package names other systems only; elsewhere, a missing UIKit is a mistake."""
    named = set(re.findall(r"\.(iOS|macOS|watchOS|tvOS|visionOS)\(", _manifest(project)))
    return bool(named) and "macOS" not in named


def _obstacle_swift() -> Optional[str]:
    """Apple's command line tools come with Swift, but "swift test" needs Xcode's libraries."""
    if sys.platform != "darwin" or shutil.which("swift") != "/usr/bin/swift":
        return None
    selected = os.environ.get("DEVELOPER_DIR", "")
    if not selected:
        try:
            selected = subprocess.run(
                ["/usr/bin/xcode-select", "-p"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return None
    if "/CommandLineTools" not in selected:
        return None
    return "Swift tests need Xcode; only Apple's command line tools are in use"


def _is_gradle(project: Path) -> bool:
    return any((project / name).is_file() for name in GRADLE_FILES) and any(
        GRADLE_TESTS.search(path.relative_to(project).as_posix()) for path in _files(project)
    )


def _obstacle_gradle(project: Path) -> Optional[str]:
    if not _local_connections():
        # Gradle talks to the process that runs the tests, even without its daemon.
        return "Gradle's tests need local connections, which the macOS sandbox does not allow"
    if any(_any(project, ending, ANDROID) for ending in (".gradle", ".kts", ".versions.toml")):
        return "tests of Android projects are not supported yet"
    if (project / "gradlew").is_file():
        jar = project / "gradle" / "wrapper" / "gradle-wrapper.jar"
        if not jar.is_file():
            return "gradle/wrapper/gradle-wrapper.jar is missing or ignored by Git"
    if not os.environ.get("JAVA_HOME") and not shutil.which("java"):
        return "Gradle needs Java, which was not found"
    return None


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
    writable = [cache]
    if any((root / name).is_file() for name in GRADLE_FILES) and _local_connections():
        env.update(_gradle_environment(cache))
    if (root / "Package.swift").is_file():
        env.update(_swift_environment(cache, [root, *([project] if project else [])]))
        if sys.platform == "darwin":
            writable.append(_swift_temporary(cache))
            env["DIRHELPER_USER_DIR_SUFFIX"] = writable[-1].name
    if not {"GOCACHE", "CARGO_TARGET_DIR", "GRADLE_USER_HOME", "ANKA_SWIFT"} & set(env):
        return env, []
    _prepare(cache)
    return env, writable


def _gradle_environment(cache: Path) -> Dict[str, str]:
    real = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    env = {"GRADLE_USER_HOME": str(cache / "gradle"), "ANKA_GRADLE": str(real)}
    if (real / "caches" / "modules-2").is_dir():
        env["GRADLE_RO_DEP_CACHE"] = str(real / "caches")
    if os.environ.get("JAVA_HOME"):
        env["JAVA_HOME"] = os.environ["JAVA_HOME"]
    return env


def _swift_environment(cache: Path, projects: List[Path]) -> Dict[str, str]:
    folder = cache / "swift"
    env = {
        "ANKA_SWIFT": str(folder),
        "SWIFTPM_BUILD_DIR": str(folder / "build"),
        "CLANG_MODULE_CACHE_PATH": str(folder / "modules"),
    }
    for place in projects:
        if (place / ".build" / "workspace-state.json").is_file():
            env["ANKA_SWIFT_PACKAGES"] = str(place.resolve() / ".build")
            # Never the folder of a run without packages: Swift made real folders in that one.
            env["SWIFTPM_BUILD_DIR"] = str(folder / "linked")
            break
    if os.environ.get("DEVELOPER_DIR"):
        env["DEVELOPER_DIR"] = os.environ["DEVELOPER_DIR"]
    return env


def _swift_temporary(cache: Path) -> Path:
    """Return a folder for files that Swift tools are about to replace.

    In a sandbox, Apple's libraries write them to the user's temporary folder, whatever TMPDIR
    says. That one belongs to all programs, so the tools are sent to a folder of their own in it.
    """
    user_folder = 65537  # _CS_DARWIN_USER_TEMP_DIR, a name Python does not know.
    folder = Path(os.confstr(user_folder) or "/tmp") / f"anka-{cache.name}"
    _drop_link(folder)
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def _cache_folder(root: Path) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "anka" / "builds"
    return base / hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]


def _prepare(cache: Path) -> None:
    """Make the folder, once a day dropping it when too large, and others when unused."""
    stamp = cache / "used"
    _drop_link(cache)
    _drop_link(stamp)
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
        _drop_oldest(cache.parent, now)
    except OSError:
        cache.mkdir(parents=True, exist_ok=True)


def _drop_oldest(caches: Path, now: float) -> None:
    """Keep the caches of all projects together below their limit."""
    found = []
    for folder in caches.iterdir():
        used = folder / "used"
        if used.exists() and not folder.is_symlink():
            found.append((used.stat().st_mtime, _size(folder), folder))
    total = sum(size for _used, size, _folder in found)
    for last, size, folder in sorted(found):
        if total <= MAX_ALL_CACHES_BYTES or now - last < IN_USE_SECONDS:
            return
        shutil.rmtree(folder, ignore_errors=True)
        total -= size


def _drop_link(path: Path) -> None:
    """Commands may write here, and could leave a link that opens another folder to the next one."""
    if path.is_symlink():
        path.unlink()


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
