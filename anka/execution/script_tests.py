# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which JavaScript and TypeScript tests a change concerns, and how to run only those.

Jest and Vitest find related tests themselves. What the files name is still compared with what
they ran, because a pass must not be claimed when a test may have been left out.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from anka.execution.isolation import CommandResult
from anka.execution.script_runner import JEST, NODE, Runner
from anka.execution.source_maps import local_path
from anka.execution.untested_ranges import SCRIPTS, read_record

OTHERS = (".vue", ".svelte")  # They import scripts, but tests cannot be written in them.
RUNNABLE = (*SCRIPTS, *OTHERS)
MAX_FILES = 20_000
MAX_BYTES = 500_000
MAX_REACHED = 200
NAME = r"""["'`]([^"'`\s]{1,200})["'`]"""
# Any text that could be a path counts, as in jest.mock() or when a test starts a program.
NAMED = re.compile(NAME)
IMPORTED = re.compile(rf"(?:\bfrom|\bimport|\brequire[ \t]*\(|\bimport[ \t]*\()\s*{NAME}")
# Nobody can tell what these load: import(name), require("./" + name), import(`./${name}`).
COMPUTED = re.compile(
    r"\b(?:import|require)[ \t]*\(\s*(?:[\w(\[]|[\"'][^\"'\n]*[\"']\s*\+|`[^`]*\$\{)"
    r"|\bimport\.meta\.glob|\brequire\.context\b"
)
# Only by how lines start: "/*" can be part of a pattern such as "src/**/*.js".
COMMENT = re.compile(r"^[ \t]*(?://|/\*|\*)[^\n]*", re.MULTILINE)
DATA = re.compile(r"\.(?:css|gif|html?|jpe?g|json|less|md|png|sass|scss|svg|txt|wasm|webp|ya?ml)$")
# Such files take part in every test, whether or not a test names them.
SETTINGS = re.compile(
    r"(?:^|/)(?:__mocks__/.*|[^/]*\.(?:config|workspace)\.\w+|\.[^/]*rc\.\w+|[^/]*setup[^/]*)$"
)
JEST_STYLE = re.compile(r"(?:^|/)(?:__tests__/.*|(?:[^/]*\.)?(?:test|spec))\.[cm]?[jt]sx?$")
NODE_STYLE = re.compile(
    r"(?:^|/)(?:test/.*|test-[^/]*|(?:[^/]*[._-])?test)\.(?P<ending>[cm]?[jt]s)$"
)
BUILTIN = {
    *("assert", "async_hooks", "buffer", "child_process", "cluster", "console", "constants"),
    *("crypto", "dgram", "diagnostics_channel", "dns", "domain", "events", "fs", "http"),
    *("http2", "https", "inspector", "module", "net", "os", "path", "perf_hooks", "process"),
    *("punycode", "querystring", "readline", "repl", "stream", "string_decoder", "timers"),
    *("tls", "trace_events", "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib"),
}
NODE_FAILED = re.compile(r"^\S+ fail [1-9]\d*$", re.MULTILINE)
NODE_PASSED = re.compile(r"^\S+ pass [1-9]\d*$", re.MULTILINE)
ANSI = re.compile(r"\x1b\[[\d;]*m")


class ScriptTests:
    """The script tests of a project, and which files use which."""

    def __init__(
        self,
        root: Path,
        files: Sequence[str],
        contents: Mapping[str, Optional[bytes]],
        runner: Runner,
    ) -> None:
        self.root = root
        self.contents = contents
        self.runner = runner
        self.files = [path for path in files if path.endswith(RUNNABLE)][:MAX_FILES]
        self.all = {path for path in self.files if self._is_test(path)}
        # Which files use a file, and whether some use could not be made out.
        self._users: Optional[Dict[str, Set[str]]] = None
        self.unclear = len(self.files) == MAX_FILES

    def _is_test(self, path: str) -> bool:
        if self.runner.tool != NODE:
            return bool(JEST_STYLE.search(path))
        if self.runner.names:
            return any(
                _pattern(name, name in self.runner.quoted).fullmatch(path)
                for name in self.runner.names
            )
        found = NODE_STYLE.search(path)
        return found is not None and (not found["ending"].endswith("ts") or _reads_types())

    def reached(self, changed: Sequence[str], all_of_them: bool) -> Set[str]:
        """Return the tests that use these files, also through others.

        ``all_of_them``: none if some may be missing.
        """
        users = self._using()
        tests: Set[str] = set()
        if all_of_them and (self.unclear or not self.runner.alone):
            return set()
        settings = self._settings()
        for path in changed:
            seen, waiting = {path}, [path]
            while waiting:
                more = users.get(waiting.pop(), set()) - seen
                seen |= more
                waiting += more
                if len(seen) > MAX_REACHED:
                    return set()
            if all_of_them and (
                # Something must use it, and settings may bring it into every test.
                not seen & self.all or any(_is_setting(item, settings) for item in seen)
            ):
                return set()
            tests |= seen & self.all
        return tests

    def _settings(self) -> str:
        """Return the text of all files that say how tests run."""
        names = [path for path in self.files if SETTINGS.search(path)]
        manifest = self._manifest()
        parts = [manifest.get("jest"), (manifest.get("scripts") or {}).get("test")]
        return "\n".join(
            [json.dumps(parts), self._text("jest.config.json"), *(self._text(n) for n in names)]
        )

    def _manifest(self) -> Dict[str, Any]:
        try:
            found = json.loads(self._text("package.json"))
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}

    def _text(self, path: str) -> str:
        if path in self.contents:
            return (self.contents[path] or b"").decode("utf-8", errors="replace")
        place = self.root / path
        try:
            if place.stat().st_size > MAX_BYTES:
                self.unclear = True
                return ""
            return place.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def _using(self) -> Dict[str, Set[str]]:
        if self._users is not None:
            return self._users
        self._users = {}
        by_name: Dict[str, List[str]] = {}
        for path in self.files:
            for name in _names(path):
                by_name.setdefault(name, []).append(path)
        known = set(self.files)
        own_name = str(self._manifest().get("name"))
        for path in self.files:
            text = self._text(path)
            for name in set(NAMED.findall(text)):
                for used in _meant(name, path, known, by_name):
                    if used != path:
                        self._users.setdefault(used, set()).add(path)
            if self.unclear or SETTINGS.search(path):
                continue
            text = COMMENT.sub("", text)
            self.unclear = COMPUTED.search(text) is not None or any(
                name == own_name
                or name.startswith((f"{own_name}/", "#"))
                or not (self._is_package(name) or _meant(name, path, known, by_name))
                for name in set(IMPORTED.findall(text))
            )
        return self._users

    def _is_package(self, name: str) -> bool:
        """Whether an import that means no script of the project is understood all the same."""
        name = name.partition("?")[0]
        if name.startswith(("node:", ".")) or name.partition("/")[0] in BUILTIN:
            return True  # With a dot: data, or a file that is not there.
        if DATA.search(name):
            return True
        parts = name.split("/")
        package = "/".join(parts[:2] if name.startswith("@") else parts[:1])
        place = self.root / "node_modules" / package
        # A link to a part of this project is no package from elsewhere.
        return place.exists() and "node_modules" in place.resolve().parts


def _names(path: str) -> List[str]:
    """Return the last part under which others can name a file."""
    place = PurePosixPath(path)
    stem = place.name.partition(".")[0] if place.suffix in OTHERS else place.stem
    return [place.parent.name if stem == "index" else stem, stem]


def _meant(name: str, user: str, known: Set[str], by_name: Mapping[str, List[str]]) -> List[str]:
    """Return the project's files that a text in a file can stand for."""
    name = name.partition("?")[0]
    if name.startswith("file:"):
        name = local_path(name)
    if name in {".", ".."} or name.startswith(("./", "../")):
        # From the file itself, or from where programs start.
        found = []
        for folder in (posixpath.dirname(user), ""):
            found += _at(posixpath.normpath(posixpath.join(folder, name)), known)
        return found
    if "/" not in name and not name.endswith(RUNNABLE):
        return []
    # An alias such as "@/shop/cart": whatever ends like that.
    last = PurePosixPath(name).name
    stem = PurePosixPath(last).stem if last.endswith(RUNNABLE) else last
    return [path for path in by_name.get(stem, ()) if path in known]


def _at(path: str, known: Set[str]) -> List[str]:
    if path in known:
        return [path]
    path = "" if path == "." else path
    stem, ending = posixpath.splitext(path)
    # TypeScript names the compiled file, "a.js", and means "a.ts".
    stems = [path, *([stem] if ending in SCRIPTS else [])]
    places = [f"{item}{end}" for item in stems if item for end in RUNNABLE]
    places += [posixpath.join(path, f"index{end}") for end in SCRIPTS]
    return [place for place in places if place in known]


def _is_setting(path: str, settings: str) -> bool:
    if SETTINGS.search(path):
        return True
    stem = re.escape(PurePosixPath(path).stem)
    return bool(re.search(rf"[\"'/]{stem}(?:\.\w+)?[\"']", settings))


def _pattern(name: str, quoted: bool) -> "re.Pattern[str]":
    """Translate a pattern as the shell reads it, or in quotes as Node does."""
    parts = []
    for part in re.split(r"(\*\*/|\*+|\?)", name[2:] if name.startswith("./") else name):
        if part == "**/" and quoted:
            parts.append(r"(?:[^/.][^/]*/)*")
        elif part.startswith("*"):
            parts.append(r"[^/]*" + ("/" if part.endswith("/") else ""))
        else:
            parts.append("[^/]" if part == "?" else re.escape(part))
    return re.compile("".join(parts))


@lru_cache(maxsize=1)
def _reads_types() -> bool:
    """Whether Node runs TypeScript, and so looks for tests in it, without being asked."""
    try:
        shown = subprocess.run(
            ["node", "--version"], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    version = tuple(int(part) for part in re.findall(r"\d+", shown)[:2])
    return version >= (23, 6) or (22, 18) <= version < (23, 0)


class ScriptRun:
    """One run of only the tests that concern these files."""

    def __init__(
        self,
        runner: Runner,
        changed: Sequence[str],
        tests: Sequence[str],
        project: Path,
        folder: Path,
        all_of_them: bool,
    ) -> None:
        self.runner = runner
        self.project = project
        self.report = folder / "report.json"
        self.tests = {path for path in tests if (project / path).exists()}
        chosen = self.tests if runner.tool == NODE else changed
        self.targets = sorted(path for path in chosen if (project / path).exists())
        self.all_of_them = all_of_them
        self._count(len(self.tests))
        folder.mkdir()

    def _count(self, number: int) -> None:
        plural = "" if number == 1 else "s"
        self.label = f"{self.runner.tool} on {number} affected test file{plural}"

    def command(self, _argv: List[str], env: Dict[str, str]) -> Tuple[List[str], Dict[str, str]]:
        """Call the tool as the project's script does, but without npm in between."""
        runner = self.runner
        places = [str(self.project / "node_modules" / ".bin"), os.environ.get("PATH", os.defpath)]
        env = {**env, "PATH": os.pathsep.join(places)}
        start = ["/usr/bin/env", *runner.start]  # For variables that the script sets.
        # Too few tests ran for any coverage that the project asks for.
        options = [item for item in runner.options if not item.startswith("--coverage")]
        targets = [f"./{path}" for path in self.targets]
        if runner.tool == NODE:
            return [*start, *options, *targets], env
        if runner.tool == JEST:
            extra = ["--coverage=false", "--json", f"--outputFile={self.report}"]
            return [*start, *options, *extra, "--findRelatedTests", *targets], env
        options = [item for item in options if item != "--run"]
        extra = ["--run", "--coverage.enabled=false", "--reporter=default", "--reporter=json"]
        extra.append(f"--outputFile.json={self.report}")
        return [*start, "related", *targets, *options, *extra], env

    def failed(self, result: CommandResult) -> Optional[bool]:
        """Return whether tests failed; None when that, or whether all ran, is not known."""
        if result.timed_out:
            return None
        if self.runner.tool == NODE:
            output = ANSI.sub("", result.output)
            if result.returncode != 0:
                return True if NODE_FAILED.search(output) else None
            return False if NODE_PASSED.search(output) else None
        try:
            report = json.loads(read_record(self.report) or b"{}")
            files = {
                os.path.relpath(item["name"], self.project).replace(os.sep, "/"): item["status"]
                for item in report["testResults"]
            }
            failed = report["numFailedTests"] > 0 or "failed" in files.values()
            passed = report["numPassedTests"] > 0
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        self._count(len(files))
        if failed:
            return True
        if result.returncode != 0 or not passed:
            return None
        # The tool may not see a use that the files show, such as a program that a test starts.
        return None if self.all_of_them and not self.tests <= set(files) else False
