# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A security finding counts only when a test fails on the code as it is."""

import pytest

from anka import review_proof
from anka.execution.isolation import CommandResult, isolation_available
from anka.review_proof import judge, prove

NEEDS_SANDBOX = pytest.mark.skipif(not isolation_available(), reason="no sandbox here")
CALC = "def add(a, b):\n    return a - b\n"
FAILS = "from calc import add\n\ndef test_proof():\n    assert add(1, 2) == 3, 'sum is wrong'\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "calc.py").write_text(CALC, encoding="utf-8")
    (tmp_path / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    return tmp_path


def test_a_failing_assertion_proves():
    assert judge(1, "E       AssertionError: sum is wrong").proven


def test_a_passing_test_proves_nothing():
    assert not judge(0, "1 passed").proven


def test_a_syntax_error_proves_nothing():
    proof = judge(1, "E   SyntaxError: invalid syntax\nAssertionError in text")
    assert not proof.proven


def test_an_import_error_proves_nothing():
    assert not judge(2, "ERROR collecting anka_proof_test.py\nModuleNotFoundError").proven


def test_a_hostile_output_line_cannot_prove_by_itself():
    # Only the test's own failure counts; words in the output of a crash do not.
    assert not judge(139, "segmentation fault, AssertionError mentioned").proven


def test_a_different_failure_does_not_prove_the_named_one():
    output = "E       AssertionError: unrelated"
    assert not judge(1, output, must_show="sum is wrong").proven
    assert judge(1, "E       AssertionError: sum is wrong", must_show="sum is wrong").proven


def test_an_untrusted_project_runs_nothing(project, monkeypatch):
    def run(*args, **kwargs):
        raise AssertionError("must not run")

    monkeypatch.setattr(review_proof, "run_isolated", run)
    assert not prove(project, FAILS, trusted=False).proven


def test_without_a_sandbox_nothing_runs(project, monkeypatch):
    def run(*args, **kwargs):
        raise AssertionError("must not run")

    monkeypatch.setattr(review_proof, "run_isolated", run)
    monkeypatch.setattr(review_proof, "isolation_available", lambda: False)
    proof = prove(project, FAILS, trusted=True)
    assert not proof.proven and "no sandbox" in proof.reason


def test_a_test_without_the_proof_function_is_refused(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    assert not prove(project, "def test_other():\n    assert False\n", trusted=True).proven


def test_a_long_test_is_refused(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    long = "def test_proof():\n" + "    x = 1\n" * 2000
    assert not prove(project, long, trusted=True).proven


@NEEDS_SANDBOX
def test_a_real_sandbox_run_proves_the_bug(project):
    assert prove(project, FAILS, trusted=True, must_show="sum is wrong").proven


@NEEDS_SANDBOX
def test_a_real_sandbox_run_on_correct_code_does_not_prove(project):
    (project / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    assert not prove(project, FAILS, trusted=True).proven


@NEEDS_SANDBOX
def test_the_real_project_is_not_changed_by_a_proof(project):
    before = sorted(path.name for path in project.iterdir())
    prove(project, FAILS, trusted=True)
    assert sorted(path.name for path in project.iterdir()) == before
    assert not (project / review_proof.PROOF_FILE).exists()


@NEEDS_SANDBOX
def test_credentials_are_not_copied_into_the_run(project, monkeypatch):
    seen = {}

    def run(argv, cwd, **kwargs):
        seen["names"] = sorted(path.name for path in cwd.iterdir())
        return CommandResult(returncode=0, output="1 passed", duration_seconds=0.0)

    monkeypatch.setattr(review_proof, "run_isolated", run)
    prove(project, FAILS, trusted=True)
    assert ".env" not in seen["names"] and "calc.py" in seen["names"]
