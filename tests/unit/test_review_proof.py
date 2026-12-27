# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A security finding counts only when a test fails on the code as it is."""

import pytest

from anka import review_proof
from anka.execution.isolation import CommandResult, isolation_available
from anka.review_proof import judge, prove, touch_for, traced

NEEDS_SANDBOX = pytest.mark.skipif(not isolation_available(), reason="no sandbox here")
CALC = "def add(a, b):\n    return a - b\n"
FAILS = "from calc import add\n\ndef test_proof():\n    assert add(1, 2) == 3, 'sum is wrong'\n"


TOUCH = ("calc.py", 1, 2)  # The function add, which the failing test runs.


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
    assert not prove(project, FAILS, trusted=False, touch=TOUCH).proven


def test_without_a_sandbox_nothing_runs(project, monkeypatch):
    def run(*args, **kwargs):
        raise AssertionError("must not run")

    monkeypatch.setattr(review_proof, "run_isolated", run)
    monkeypatch.setattr(review_proof, "isolation_available", lambda: False)
    proof = prove(project, FAILS, trusted=True, touch=TOUCH)
    assert not proof.proven and "no sandbox" in proof.reason


def test_a_test_without_the_proof_function_is_refused(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    assert not prove(
        project, "def test_other():\n    assert False\n", trusted=True, touch=TOUCH
    ).proven


def test_a_long_test_is_refused(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    long = "def test_proof():\n" + "    x = 1\n" * 2000
    assert not prove(project, long, trusted=True, touch=TOUCH).proven


@NEEDS_SANDBOX
def test_a_real_sandbox_run_proves_the_bug(project):
    assert prove(project, FAILS, trusted=True, must_show="sum is wrong", touch=TOUCH).proven


@NEEDS_SANDBOX
def test_a_real_sandbox_run_on_correct_code_does_not_prove(project):
    (project / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    assert not prove(project, FAILS, trusted=True, touch=TOUCH).proven


@NEEDS_SANDBOX
def test_the_real_project_is_not_changed_by_a_proof(project):
    before = sorted(path.name for path in project.iterdir())
    prove(project, FAILS, trusted=True, touch=TOUCH)
    assert sorted(path.name for path in project.iterdir()) == before
    assert not (project / review_proof.PROOF_FILE).exists()


@NEEDS_SANDBOX
def test_credentials_are_not_copied_into_the_run(project, monkeypatch):
    seen = {}

    def run(argv, cwd, **kwargs):
        seen["names"] = sorted(path.name for path in cwd.iterdir())
        return CommandResult(returncode=0, output="1 passed", duration_seconds=0.0)

    monkeypatch.setattr(review_proof, "run_isolated", run)
    prove(project, FAILS, trusted=True, touch=TOUCH)
    assert ".env" not in seen["names"] and "calc.py" in seen["names"]


def test_a_test_that_never_runs_the_code_is_not_a_proof(project):
    # The assertion fails, with the right words, but the finding's own function never runs.
    lazy = "def test_proof():\n    assert False, 'anka-proof-x'\n"
    proof = prove_with_fake_run(project, lazy, output="E   AssertionError: anka-proof-x")
    assert not proof.proven and "never reached the code" in proof.reason


def test_a_finding_outside_python_cannot_be_proven(project):
    proof = prove(project, FAILS, trusted=True, touch=None)
    assert not proof.proven and "not in a Python file" in proof.reason


def test_the_function_of_a_finding_is_what_must_run():
    text = "def outer():\n    def inner():\n        return 1\n    return inner\n"
    assert touch_for(text, "m.py", 3) == ("m.py", 2, 3)
    assert touch_for(text, "m.py", 4) == ("m.py", 1, 4)
    assert touch_for("x = 1\n", "m.py", 1) == ("m.py", 1, 1)
    assert touch_for("x = 1\n", "m.txt", 1) is None


def test_a_hit_must_be_in_the_finding_place():
    assert traced([("calc.py", 2)], ("calc.py", 1, 2))
    assert not traced([("other.py", 2)], ("calc.py", 1, 2))
    assert not traced([("calc.py", 9)], ("calc.py", 1, 2))


def test_a_test_that_replaces_what_it_checks_is_refused_before_it_runs(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    proof = prove(
        project,
        "def test_proof(monkeypatch):\n    monkeypatch.setattr(calc, 'add', lambda a, b: 3)\n",
        trusted=True,
        touch=TOUCH,
    )
    assert not proof.proven and "replaces" in proof.reason


def test_a_test_that_writes_is_refused_before_it_runs(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    monkeypatch.setattr(review_proof, "run_isolated", lambda *a, **k: 1 / 0)
    writing = "def test_proof():\n    open('calc.py', 'w').write('x')\n"
    proof = prove(project, writing, trusted=True, touch=TOUCH)
    assert not proof.proven and "writes files" in proof.reason


def test_a_test_that_changes_the_copy_is_not_a_proof(project, monkeypatch):
    monkeypatch.setattr(review_proof, "isolation_available", lambda: True)
    proof = prove_with_fake_run(
        project, FAILS, output="E   AssertionError: sum is wrong", change="calc.py"
    )
    assert not proof.proven and "changed the project" in proof.reason


def prove_with_fake_run(project, source, output, change=None):
    """prove() with the sandbox replaced by a run that prints the given output."""
    import anka.review_proof as module

    original = module.run_isolated
    original_available = module.isolation_available

    def fake(argv, cwd, **kwargs):
        if change:
            (cwd / change).write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        return CommandResult(returncode=1, output=output, duration_seconds=0.0)

    module.run_isolated = fake
    module.isolation_available = lambda: True
    try:
        return module.prove(project, source, trusted=True, must_show="", touch=TOUCH)
    finally:
        module.run_isolated = original
        module.isolation_available = original_available
