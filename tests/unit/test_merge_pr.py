# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Merging a pull request: only the one the user named, only when approved and green, asked once."""

import json
import os
import sys

import pytest

from anka import merge_pr

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gh is a shell script")

GREEN = {
    "number": 7,
    "state": "OPEN",
    "isDraft": False,
    "reviewDecision": "APPROVED",
    "mergeStateStatus": "CLEAN",
    "headRefOid": "a" * 40,
    "statusCheckRollup": [{"name": "tests", "conclusion": "SUCCESS"}],
}

# A strict stand-in for gh: it accepts exactly the two commands Anka may run, and logs merges.
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
log = os.environ["FAKE_GH_LOG"]
if args[:2] == ["pr", "view"] and args[2:4] == ["7", "--json"] and len(args) == 5:
    sys.stdout.write(open(os.environ["FAKE_GH_FACTS"], encoding="utf-8").read())
    sys.exit(0)
if args[:2] == ["pr", "merge"]:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(args) + "\\n")
    sys.exit(0)
sys.stderr.write("stand-in gh refuses: " + " ".join(args) + "\\n")
sys.exit(2)
"""


@pytest.fixture
def gh(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "gh"
    script.write_text(FAKE_GH, encoding="utf-8")
    script.chmod(0o755)
    facts = tmp_path / "facts.json"
    log = tmp_path / "merges.log"
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_FACTS", str(facts))
    monkeypatch.setenv("FAKE_GH_LOG", str(log))

    class Stand:
        def set(self, **changes):
            facts.write_text(json.dumps({**GREEN, **changes}), encoding="utf-8")

        def merges(self):
            return (
                []
                if not log.exists()
                else [json.loads(line) for line in log.read_text().splitlines()]
            )

    stand = Stand()
    stand.set()
    return stand


def no(question):
    raise AssertionError("must not ask")


def test_a_named_approved_green_pull_request_is_merged_after_one_question(gh, tmp_path):
    asked = []

    def once(question):
        asked.append(question)
        return True

    verdict = merge_pr.merge(tmp_path, 7, named_by_user=True, ask=once)
    assert verdict.merged and len(asked) == 1
    assert gh.merges() == [["pr", "merge", "7", "--merge", "--match-head-commit", "a" * 40]]


def test_a_pull_request_the_user_did_not_name_is_never_merged(gh, tmp_path):
    verdict = merge_pr.merge(tmp_path, 7, named_by_user=False, ask=no)
    assert not verdict.merged and gh.merges() == []


@pytest.mark.parametrize(
    "changes, words",
    [
        ({"reviewDecision": ""}, "approved"),
        ({"reviewDecision": "REVIEW_REQUIRED"}, "approved"),
        ({"statusCheckRollup": [{"name": "tests", "conclusion": "FAILURE"}]}, "did not pass"),
        ({"statusCheckRollup": [{"name": "tests", "state": "PENDING"}]}, "did not pass"),
        ({"statusCheckRollup": []}, "no checks"),
        ({"isDraft": True}, "draft"),
        ({"state": "CLOSED"}, "not open"),
        ({"mergeStateStatus": "DIRTY"}, "can be merged"),
    ],
)
def test_any_missing_condition_refuses_without_asking(gh, tmp_path, changes, words):
    gh.set(**changes)
    verdict = merge_pr.merge(tmp_path, 7, named_by_user=True, ask=no)
    assert not verdict.merged and words in verdict.reason
    assert gh.merges() == []


def test_a_no_from_the_user_ends_it(gh, tmp_path):
    verdict = merge_pr.merge(tmp_path, 7, named_by_user=True, ask=lambda q: False)
    assert not verdict.merged and verdict.reason == "the user said no"
    assert gh.merges() == []


def test_the_merge_never_forces_or_uses_admin(gh, tmp_path):
    merge_pr.merge(tmp_path, 7, named_by_user=True, ask=lambda q: True)
    for command in gh.merges():
        assert (
            "--admin" not in command
            and "--force" not in command
            and "--delete-branch" not in command
        )


def test_a_branch_that_moved_is_refused_by_the_head_check(gh, tmp_path):
    # The merge names the commit that was read; GitHub refuses it when the head has moved.
    merge_pr.merge(tmp_path, 7, named_by_user=True, ask=lambda q: True)
    assert gh.merges()[0][-1] == "a" * 40


def test_a_hostile_check_name_is_only_text(gh, tmp_path):
    gh.set(statusCheckRollup=[{"name": "ok; rm -rf ~", "conclusion": "FAILURE"}])
    verdict = merge_pr.merge(tmp_path, 7, named_by_user=True, ask=no)
    assert not verdict.merged and gh.merges() == []


def test_blocked_by_is_empty_only_for_a_green_approved_pull_request():
    assert merge_pr.blocked_by(GREEN) == []
    assert merge_pr.blocked_by({**GREEN, "reviewDecision": None})


def test_the_command_merges_the_named_pull_request_after_a_yes(gh, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    main = __import__("importlib").import_module("anka.cli.main")
    result = CliRunner().invoke(main.app, ["merge", "7", "--root", str(tmp_path)], input="y\n")
    assert result.exit_code == 0, result.output
    assert gh.merges() and gh.merges()[0][2] == "7"


def test_the_command_merges_nothing_after_a_no(gh, tmp_path):
    from typer.testing import CliRunner

    main = __import__("importlib").import_module("anka.cli.main")
    result = CliRunner().invoke(main.app, ["merge", "7", "--root", str(tmp_path)], input="n\n")
    assert result.exit_code == 1 and gh.merges() == []
