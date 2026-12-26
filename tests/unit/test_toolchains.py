# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Projects in other languages are tested without configuration, inside the sandbox."""

import os
import shutil
import time

import pytest

from anka.agent.tools import _looks_like_tests
from anka.execution import toolchains
from anka.execution.changes import FileChange
from anka.execution.toolchains import build_environment, find_test_commands, make_test_command
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from tests.unit.test_agent import needs_commands

GO = {
    "go.mod": "module x\n\ngo 1.21\n",
    "a.go": "package x\n\nfunc Add(a, b int) int { return a + b }\n",
    "a_test.go": 'package x\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n'
    '\tif Add(1, 2) != 3 {\n\t\tt.Fatal("wrong")\n\t}\n}\n',
}
RUST = {
    "Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n',
    "src/lib.rs": "pub fn add(a: i32, b: i32) -> i32 { a + b }\n\n#[test]\n"
    "fn adds() { assert_eq!(add(1, 2), 3); }\n",
}
MAKE = {"Makefile": "all:\n\ntest: all\n\tgrep -q 'a + b' a.txt\n", "a.txt": "a + b\n"}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache"


def build(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@needs_commands
@pytest.mark.parametrize(
    "tool, files, source",
    [("go", GO, "a.go"), ("cargo", RUST, "src/lib.rs"), ("make", MAKE, "a.txt")],
)
def test_right_and_wrong_changes_are_told_apart(tool, files, source, tmp_path, cache):
    if shutil.which(tool) is None:
        pytest.skip(f"{tool} is not installed")
    root = build(tmp_path / "project", files)
    validator = WorkspaceValidator(root, timeout_seconds=120)
    right = validator.validate([])
    assert right.status is ValidationStatus.PASSED, right.output
    wrong = files[source].replace("a + b", "a - b").encode()
    report = validator.validate([FileChange(source, files[source].encode(), wrong)])
    assert report.status is ValidationStatus.FAILED
    # What was built stays out of the project.
    assert {path.name for path in root.rglob("*")} <= {"src", *(n.split("/")[-1] for n in files)}


@needs_commands
def test_packages_that_were_never_downloaded_do_not_blame_the_change(tmp_path, cache):
    if shutil.which("cargo") is None:
        pytest.skip("cargo is not installed")
    root = build(tmp_path / "project", RUST)
    with (root / "Cargo.toml").open("a") as manifest:
        manifest.write('[dependencies]\nno-such-package-anka = "1"\n')
    report = WorkspaceValidator(root, timeout_seconds=120).validate([])
    assert report.status is ValidationStatus.NOT_RUN and "not downloaded" in report.reason


@pytest.mark.parametrize(
    "text",
    [
        "you may wish to retry without the offline flag.",
        "you may wish to retry without `--offline`",
        "module lookup disabled by GOPROXY=off",
        "Cannot access central in offline mode and the artifact x:y:1 has not been downloaded",
        "Could not find gem 'rspec' in locally installed gems.",
    ],
)
def test_wordings_of_missing_downloads(text):
    assert toolchains.NOT_DOWNLOADED.search(text)
    assert not toolchains.NOT_DOWNLOADED.search("assertion failed: expected 3, got -1")


def test_only_projects_with_tests_get_a_command(tmp_path, monkeypatch):
    monkeypatch.setattr(toolchains.shutil, "which", lambda name: f"/bin/{name}")

    def labels(name, files):
        return [item.label for item in find_test_commands(build(tmp_path / name, files))]

    assert labels("go", GO) == ["go test ./..."]
    assert labels("rust", RUST) == ["cargo test --offline --quiet"]
    assert labels("quiet", {"go.mod": "", "a.go": "", "Cargo.toml": "", "a.rs": "fn a() {}"}) == []
    assert labels("built", {"Cargo.toml": "", "target/a.rs": "#[test]"}) == []
    assert labels("maven", {"pom.xml": "", "src/test/java/A.java": ""}) == ["mvn -o -q -B test"]
    assert labels("ruby", {"Gemfile": "", "spec/a_spec.rb": ""}) == ["bundle exec rspec"]
    assert labels("rake", {"Rakefile": "", "test/a.rb": ""}) == ["rake test"]
    assert make_test_command(build(tmp_path / "make", MAKE)).label == "make test"
    assert make_test_command(build(tmp_path / "var", {"Makefile": "test := 1\n"})) is None


def test_the_cache_is_used_only_where_needed_and_does_not_grow_forever(tmp_path, cache):
    assert build_environment(build(tmp_path / "py", {"a.py": ""})) == ({}, [])
    root = build(tmp_path / "go", GO)
    env, [folder] = build_environment(root)
    assert env["GOPROXY"] == "off" and env["GOCACHE"].startswith(str(folder))
    # A copy uses what was built for the project.
    assert build_environment(build(tmp_path / "copy", GO), root)[1] == [folder]
    old = folder.parent / "old"
    build(old, {"used": "", "big": ""})
    month = time.time() - 31 * 86_400
    os.utime(old / "used", (month, month))
    os.utime(folder / "used", (month, month))
    build_environment(root)
    assert not old.exists() and folder.exists()


def test_all_caches_together_have_a_limit_and_one_in_use_stays(tmp_path, cache, monkeypatch):
    monkeypatch.setattr(toolchains, "MAX_ALL_CACHES_BYTES", 250)
    root = build(tmp_path / "go", GO)
    folder = build_environment(root)[1][0]
    for name, days in (("oldest", 9), ("older", 5), ("today", 0)):
        build(folder.parent / name, {"used": "", "big": "x" * 100})
        when = time.time() - days * 86_400
        os.utime(folder.parent / name / "used", (when, when))
    (folder / "used").unlink()
    build_environment(root)
    assert sorted(p.name for p in folder.parent.iterdir() if p != folder) == ["older", "today"]
    monkeypatch.setattr(toolchains, "MAX_ALL_CACHES_BYTES", 1)
    (folder / "used").unlink()
    build_environment(root)
    assert sorted(p.name for p in folder.parent.iterdir() if p != folder) == ["today"]


def test_test_commands_of_other_languages_count_as_tests():
    for command in ("go test ./...", "cargo test", "mvn -o test", "bundle exec rspec"):
        assert _looks_like_tests(command)
