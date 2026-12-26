# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Gradle and Swift packages; Gradle is a stand-in, because it is rarely installed."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from anka.cli import language
from anka.execution import toolchains
from anka.execution.changes import FileChange
from anka.execution.isolation import run_isolated
from anka.execution.toolchains import build_environment, find_test_commands, why_untested
from anka.execution.validation import ValidationStatus, WorkspaceValidator, _Command
from tests.unit.test_agent import needs_commands, needs_sandbox
from tests.unit.test_toolchains import GO, build, cache  # noqa: F401

JAR = "gradle/wrapper/gradle-wrapper.jar"
# Behaves like Gradle's wrapper: it takes a lock beside the version it needs, then starts it.
WRAPPER = """\
#!/bin/sh
[ "$*" = "--offline --no-daemon --console=plain test" ] || { echo "arguments: $*"; exit 9; }
place=$GRADLE_USER_HOME/wrapper/dists/gradle-8.5-bin/abc
mkdir -p "$place" && : > "$place/gradle-8.5-bin.zip.lck" || exit 8
if [ ! -f "$place/gradle-8.5-bin.zip.ok" ]; then
  echo Downloading https://services.gradle.org/distributions/gradle-8.5-bin.zip
  exit 1
fi
exec "$place/gradle-8.5/bin/gradle" "$@"
"""
# The source file holds what Gradle would say about it.
TOOL = """\
#!/bin/sh
grep -q daemon=false "$GRADLE_USER_HOME/gradle.properties" || exit 7
[ -d "$GRADLE_RO_DEP_CACHE/modules-2" ] || exit 6
cat src/main/java/A.java
! grep -q FAILED src/main/java/A.java
"""
SOURCE = "src/main/java/A.java"
GRADLE = {
    "build.gradle": "plugins { id 'java' }\n",
    "gradlew": WRAPPER,
    JAR: "",
    SOURCE: "> Task :compileJava\n> Task :test\n",
    "src/test/java/ATest.java": "",
}
MANIFEST = """\
// swift-tools-version:5.9
import PackageDescription
let package = Package(name: "X", platforms: [.macOS(.v14)], targets: [
    .target(name: "X"), .testTarget(name: "XTests", dependencies: ["X"]),
])
"""
SWIFT = {
    "Package.swift": MANIFEST,
    "Sources/X/X.swift": "public func add(_ a: Int, _ b: Int) -> Int { a + b }\n",
    "Tests/XTests/XTests.swift": "import Testing\n@testable import X\n"
    "@Test func adds() { #expect(add(1, 2) == 3) }\n",
}
TOOLS = Path("/Library/Developer/CommandLineTools/Library/Developer")


@pytest.fixture
def gradle_home(tmp_path, monkeypatch, cache):  # noqa: F811
    """A user's Gradle folder with one version and some packages, on a system that can use it."""
    home = tmp_path / "gradle home"
    version = "wrapper/dists/gradle-8.5-bin/abc/"
    build(home, {version + "gradle-8.5-bin.zip.ok": "", version + "gradle-8.5/bin/gradle": TOOL})
    (home / version / "gradle-8.5/bin/gradle").chmod(0o755)
    (home / "caches" / "modules-2").mkdir(parents=True)
    monkeypatch.setenv("GRADLE_USER_HOME", str(home))
    monkeypatch.setenv("JAVA_HOME", "/java")
    monkeypatch.setattr(toolchains, "_local_connections", lambda: True)
    return home


def listing(folder):
    return sorted((str(path), path.lstat().st_mtime_ns) for path in folder.rglob("*"))


def outcome(root, change=None):
    changes = [] if change is None else [FileChange(SOURCE, b"", change.encode())]
    report = WorkspaceValidator(root, timeout_seconds=30).validate(changes)
    return report.status, report.reason


@needs_commands
def test_gradle_runs_a_downloaded_version_without_touching_the_users_folder(tmp_path, gradle_home):
    root = build(tmp_path / "project", GRADLE)  # Its gradlew is not executable.
    before = listing(gradle_home)
    for _ in range(2):  # The second time, the links are there already.
        report = WorkspaceValidator(root, timeout_seconds=30).validate([])
        assert report.status is ValidationStatus.PASSED, report.output
        assert report.commands == ["./gradlew --offline test"]
    assert listing(gradle_home) == before


@needs_commands
def test_what_gradle_says_is_understood(tmp_path, gradle_home):
    root = build(tmp_path / "project", GRADLE)
    failed, not_run = ValidationStatus.FAILED, ValidationStatus.NOT_RUN
    code = "./gradlew --offline test exited with code 1"
    assert outcome(root, "> Task :test FAILED\n") == (failed, code)
    compiling = "> Task :compileJava FAILED\nA.java:1: error: ';' expected\n"
    assert outcome(root, compiling) == (failed, code)
    for said in ("> Task :compileTestJava\n> Task :test NO-SOURCE\n", "BUILD SUCCESSFUL\n"):
        assert outcome(root, said) == (not_run, toolchains.NOTHING_RAN)
    for suffix in ("FROM-CACHE", "UP-TO-DATE"):
        assert outcome(root, f"> Task :test {suffix}\n")[0] is ValidationStatus.PASSED
    missing = "FAILED\n> No cached version of a:b:1 available for offline mode.\n"
    status, reason = outcome(root, missing)
    assert status is not_run and "not downloaded" in reason
    nothing = "FAILED\nTask 'test' not found in root project 'x'.\n"
    assert outcome(root, nothing) == (not_run, "no tests were collected")
    locked = "FAILED\n> Timeout waiting to lock journal cache (/x). It is in use.\n"
    assert outcome(root, locked) == (not_run, "another Gradle run was using the same cache")


@needs_commands
def test_a_gradle_version_that_was_never_downloaded_does_not_blame_the_change(
    tmp_path, gradle_home
):
    shutil.rmtree(gradle_home / "wrapper")
    status, reason = outcome(build(tmp_path / "project", GRADLE))
    assert status is ValidationStatus.NOT_RUN and "not downloaded" in reason


@needs_commands
def test_an_installed_gradle_is_used_without_a_wrapper(tmp_path, gradle_home, monkeypatch):
    tool = build(tmp_path / "bin", {"gradle": TOOL}) / "gradle"
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tool.parent}{os.pathsep}{os.environ['PATH']}")
    files = {name: text for name, text in GRADLE.items() if name not in {"gradlew", JAR}}
    report = WorkspaceValidator(build(tmp_path / "project", files)).validate([])
    assert report.status is ValidationStatus.PASSED, report.output
    assert report.commands == ["gradle --offline test"]


def test_gradle_projects_that_cannot_be_tested_say_why(tmp_path, gradle_home, monkeypatch):
    def found(name, files):
        project = build(tmp_path / name, files)
        return [item.label for item in find_test_commands(project)], why_untested(project)

    assert found("plain", GRADLE) == (["./gradlew --offline test"], None)
    kotlin = {"build.gradle.kts": "", "app/src/jvmTest/kotlin/a/B.kt": "", "gradlew": "", JAR: ""}
    assert found("kotlin", kotlin)[0] == ["./gradlew --offline test"]
    assert found("untested", {"build.gradle.kts": "", "src/main/kotlin/B.kt": ""}) == ([], None)
    commands, reason = found("jar", {k: v for k, v in GRADLE.items() if k != JAR})
    assert commands == [] and JAR in reason
    plugin = "plugins { id 'com.android.application' version '8.1' }"
    commands, reason = found("android", {**GRADLE, "app/build.gradle": plugin})
    assert commands == [] and "Android" in reason
    monkeypatch.setattr(toolchains, "_local_connections", lambda: False)
    commands, reason = found("mac", GRADLE)
    assert commands == [] and "local connections" in reason
    sdk = '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.7.2"/>'
    assert ".NET" in why_untested(build(tmp_path / "net", {"T/T.csproj": sdk}))


def test_maven_goes_first_in_projects_with_both(tmp_path, gradle_home, monkeypatch):
    monkeypatch.setattr(toolchains.shutil, "which", lambda name: f"/bin/{name}")
    project = build(tmp_path / "both", {**GRADLE, "pom.xml": ""})
    assert [item.argv[0] for item in find_test_commands(project)] == ["mvn"]


@pytest.fixture
def swift(tmp_path, monkeypatch, cache):  # noqa: F811
    """The real Swift. Without Xcode, it is told where Apple's tools keep the test library."""
    if sys.platform != "darwin" or shutil.which("swift") is None:
        pytest.skip("Swift is not installed")
    if toolchains._obstacle_swift() is not None:
        frameworks, libraries = TOOLS / "Library/Frameworks", TOOLS / "usr/lib"
        if not frameworks.is_dir():
            frameworks = TOOLS / "Frameworks"
        if not (frameworks / "Testing.framework").is_dir():
            pytest.skip("Swift has no test library")
        search = f"-Xswiftc -F{frameworks} -Xlinker -F{frameworks}"
        paths = " ".join(f"-Xlinker -rpath -Xlinker {x}" for x in (frameworks, libraries))
        text = f'#!/bin/sh\nexec /usr/bin/swift "$@" {search} {paths}\n'
        tool = build(tmp_path / "bin", {"swift": text}) / "swift"
        tool.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tool.parent}{os.pathsep}{os.environ['PATH']}")
    yield
    for folder in (tmp_path / "cache/anka/builds").glob("*"):
        shutil.rmtree(toolchains._swift_temporary(folder), ignore_errors=True)


@needs_sandbox
def test_swift_packages_are_built_and_tested(tmp_path, swift):
    root = build(tmp_path / "project", SWIFT)
    validator = WorkspaceValidator(root, timeout_seconds=110)
    right = validator.validate([])
    assert right.status is ValidationStatus.PASSED, right.output

    def after(name, text):
        change = FileChange(name, SWIFT[name].encode(), text.encode())
        report = validator.validate([change])
        return report.status, report.reason

    source, tests = "Sources/X/X.swift", "Tests/XTests/XTests.swift"
    failed = (ValidationStatus.FAILED, "swift test exited with code 1")
    assert after(source, SWIFT[source].replace("a + b", "a - b")) == failed
    assert after(source, "public func add(") == failed
    assert after(tests, "let nothing = 1\n") == (ValidationStatus.NOT_RUN, toolchains.NOTHING_RAN)
    status, reason = after(source, "import UIKit\n" + SWIFT[source])
    assert status is ValidationStatus.FAILED  # It is a package for the Mac.
    assert not (root / ".build").exists()


@needs_sandbox
def test_swift_uses_downloaded_packages_and_never_blames_missing_ones(tmp_path, swift):
    source = build(
        tmp_path / "Dep",
        {
            "Package.swift": "// swift-tools-version:5.9\nimport PackageDescription\n"
            'let package = Package(name: "Dep", products: [.library(name: "Dep", '
            'targets: ["Dep"])], targets: [.target(name: "Dep")])\n',
            "Sources/Dep/D.swift": "public func one() -> Int { 1 }\n",
        },
    )
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@b", "-c", "commit.gpgsign=false"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"], ["tag", "1.0.0"]):
        subprocess.run([*git, *command], cwd=source, check=True)
    needs = f'dependencies: [.package(url: "file://{source}", from: "1.0.0")], targets: ['
    target = '.target(name: "X", dependencies: ["Dep"])'
    manifest = MANIFEST.replace("targets: [", needs, 1).replace('.target(name: "X")', target)
    root = build(tmp_path / "project", {**SWIFT, "Package.swift": manifest})
    # What the user would do once; nothing of it goes to the user's own folders.
    own, modules = tmp_path / "own", build_environment(root)[0]["CLANG_MODULE_CACHE_PATH"]
    options = [f"--{name}-path={own / name}" for name in ("cache", "config", "security")]
    subprocess.run(
        ["swift", "package", *options, "resolve"],
        cwd=root,
        env={**os.environ, "CLANG_MODULE_CACHE_PATH": modules},
        check=True,
        capture_output=True,
    )
    source.rename(tmp_path / "gone")
    report = WorkspaceValidator(root, timeout_seconds=110).validate([])
    assert report.status is ValidationStatus.PASSED, report.output
    shutil.rmtree(root / ".build")
    report = WorkspaceValidator(root, timeout_seconds=110).validate([])
    assert report.status is ValidationStatus.NOT_RUN, report.output
    assert "not downloaded" in report.reason


def test_swift_without_xcode_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(toolchains.sys, "platform", "darwin")
    monkeypatch.setattr(toolchains.shutil, "which", lambda name: f"/usr/bin/{name}")
    project = build(tmp_path / "project", SWIFT)
    monkeypatch.setenv("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
    assert find_test_commands(project) == [] and "Xcode" in why_untested(project)
    monkeypatch.setenv("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
    assert [item.label for item in find_test_commands(project)] == ["swift test"]
    assert why_untested(project) is None
    library = build(tmp_path / "library", {"Package.swift": MANIFEST.replace("testTarget", "x")})
    assert find_test_commands(library) == []


@pytest.mark.parametrize(
    "text, ran",
    [
        ("✔ Test run with 12 tests in 3 suites passed after 0.001 seconds.", True),
        ("Executed 1 test, with 0 failures (0 unexpected) in 0.001 (0.002) seconds", True),
        ("Executed 0 tests, with 0 failures\nTest run with 0 tests in 0 suites passed", False),
        ("Build complete! (0.65s)", False),
    ],
)
def test_swift_has_to_show_that_tests_ran(text, ran):
    assert bool(toolchains.SWIFT_RAN.search(text)) is ran


def test_missing_downloads_and_missing_folders_are_recognized():
    for text in (
        "> No cached resource 'https://a/b.pom' available for offline mode.",
        "Plugin [id: 'x', version: '1'] was not found in any of the following sources:",
        "error: Failed to clone repository https://a/b:",
        "error: Git command 'git -C /x config --get remote.origin.url' failed: fatal: no",
        "error: Couldn’t fetch updates from remote repositories:",
    ):
        found = [toolchains.GRADLE_MISSING.search(text), toolchains.SWIFT_MISSING.search(text)]
        assert any(found) and not toolchains.NOT_DOWNLOADED.search(text)
    message = "error: 'project': the package at '/t/{}' cannot be accessed (doesn't exist)"
    [(outside, _reason)] = toolchains.SWIFT_OBSTACLES
    assert outside.search(message.format("Other"))
    assert not outside.search(message.format("project/Other"))


@pytest.mark.parametrize(
    "platforms, simulator", [("", False), (".iOS(.v16)", True), (".iOS(.v16), .macOS(.v13)", False)]
)
def test_only_packages_for_iphone_are_excused_for_uikit(
    tmp_path, monkeypatch, platforms, simulator
):
    monkeypatch.setattr(toolchains.shutil, "which", lambda name: f"/opt/{name}")
    bare = re.sub(r"platforms: \[.*?\], ", "", MANIFEST)
    manifest = bare.replace("targets: [", f"platforms: [{platforms}], targets: [", 1)
    [command] = find_test_commands(build(tmp_path, {**SWIFT, "Package.swift": manifest}))
    assert (toolchains.SIMULATOR[0] in command.obstacles) is simulator


@needs_commands
def test_only_commands_that_tested_something_are_named(tmp_path):
    validator = WorkspaceValidator(build(tmp_path, GRADLE), timeout_seconds=30)
    quiet = _Command("quiet", ["/bin/sh", "-c", "echo nothing"], ran=toolchains.GRADLE_RAN)
    real = _Command("real", ["/bin/sh", "-c", "exit 0"])
    validator._detect_commands = lambda _project: [real, quiet]
    report = validator.validate([])
    assert report.status is ValidationStatus.PASSED and report.commands == ["real"]


@needs_sandbox
def test_words_of_gradle_in_other_tests_do_not_hide_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    said = "Timeout waiting to lock db. error: Git command 'x'"
    test = f"def test_lock():\n    assert False, {said!r}\n"
    report = WorkspaceValidator(build(tmp_path, {"test_lock.py": test})).validate([])
    assert report.status is ValidationStatus.FAILED, report.reason


def test_every_reason_is_translated():
    obstacles = toolchains.SIMULATOR + toolchains.SWIFT_OBSTACLES + toolchains.GRADLE_OBSTACLES
    reasons = [toolchains.NOTHING_RAN, *(reason for _, reason in obstacles)]
    source = Path(toolchains.__file__).read_text(encoding="utf-8")
    reasons += re.findall(r'^ +return "(.+)"$', source, re.MULTILINE)
    assert len(reasons) >= 10
    assert [reason for reason in reasons if reason not in language.TURKISH] == []


@needs_commands
def test_a_command_cannot_open_other_folders_to_the_next_one(tmp_path, cache):  # noqa: F811
    root, private = build(tmp_path / "project", GO), tmp_path / "private"
    private.mkdir()
    env, [folder] = build_environment(root)
    (tmp_path / "scratch").mkdir()

    def run(command, writable):
        scratch = tmp_path / "scratch"
        return run_isolated(["/bin/sh", "-c", command], root, scratch, 20, env, writable=writable)

    run(f'mv "{folder}" "$TMPDIR/away"; ln -s "{private}" "{folder}"', [folder])
    env, writable = build_environment(root)
    run(f'touch "{private}/stolen"', writable)
    assert list(private.iterdir()) == [] and not folder.is_symlink()
