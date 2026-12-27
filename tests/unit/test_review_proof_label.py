# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A security finding is labelled proven or guess; a guess never blocks anything."""

from io import StringIO

import pytest

from anka import review_pr
from anka.review_pr import CheckResult, Finding, ReviewOutcome
from anka.review_proof import Proof

CODE = "```python\nfrom calc import add\n\ndef test_proof():\n    assert add(1, 2) == 3, 'anka-proof-%s'\n```"


def finding(check="security", path="calc.py"):
    return Finding(check, path, 2, "important", "add subtracts", anchor="return a - b")


def outcome(*findings_, check="security"):
    return ReviewOutcome("branch", "h", results=[CheckResult(check, True, list(findings_))])


class Scripted:
    """Answers the test-writing request one reply after another, and records the requests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    async def __call__(
        self, gateway, model, checkout, instructions, request, budget, rules, pinned
    ):
        self.requests.append(request)
        return self.replies.pop(0)


@pytest.fixture
def sandbox(monkeypatch):
    import anka.execution.isolation as isolation

    monkeypatch.setattr(isolation, "isolation_available", lambda: True)


def fake_prove(verdicts):
    calls = []

    def prove(root, code, trusted, must_show="", touch=None):
        calls.append((code, must_show))
        return verdicts.pop(0)

    return prove, calls


def run(monkeypatch, tmp_path, found, replies, verdicts, trusted=True):
    import anka.review_proof as review_proof

    # The finding's place: calc.py, whose function add is on lines 1 and 2.
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    scripted = Scripted(replies)
    prove, calls = fake_prove(verdicts)
    monkeypatch.setattr(review_pr, "_ask_reviewer", scripted)
    monkeypatch.setattr(review_proof, "prove", prove)
    review_pr._prove_security(None, "m", tmp_path, found, 1.0, None, False, trusted)
    return scripted, calls


def test_a_failing_test_proves_the_finding(monkeypatch, tmp_path, sandbox):
    found = outcome(finding())
    _, calls = run(monkeypatch, tmp_path, found, [CODE], [Proof(True, "fails")])
    assert found.results[0].findings[0].proof == "proven"
    assert calls[0][1].startswith("anka-proof-")  # The marker the test must show.


def test_a_test_that_passes_is_a_guess_with_no_retry(monkeypatch, tmp_path, sandbox):
    found = outcome(finding())
    scripted, _ = run(
        monkeypatch,
        tmp_path,
        found,
        [CODE],
        [Proof(False, "the test passed, so the code does not show the finding")],
    )
    assert found.results[0].findings[0].proof == "guess"
    assert len(scripted.requests) == 1


def test_a_bad_test_is_retried_once_with_its_error_and_can_prove(monkeypatch, tmp_path, sandbox):
    found = outcome(finding())
    bad = Proof(False, "the test did not reach its assertion, so it proves nothing")
    scripted, _ = run(monkeypatch, tmp_path, found, [CODE, CODE], [bad, Proof(True, "fails")])
    assert found.results[0].findings[0].proof == "proven"
    assert len(scripted.requests) == 2 and "did not reach its assertion" in scripted.requests[1]


def test_a_bad_test_twice_is_a_guess(monkeypatch, tmp_path, sandbox):
    found = outcome(finding())
    bad = Proof(False, "the test did not reach its assertion, so it proves nothing")
    scripted, _ = run(monkeypatch, tmp_path, found, [CODE, CODE], [bad, bad])
    assert found.results[0].findings[0].proof == "guess"
    assert len(scripted.requests) == 2


def test_a_reply_without_a_test_is_a_guess(monkeypatch, tmp_path, sandbox):
    found = outcome(finding())
    _, calls = run(monkeypatch, tmp_path, found, ["I think it is bad."], [])
    assert found.results[0].findings[0].proof == "guess" and calls == []


def test_a_finding_outside_security_gets_no_proof_at_all(monkeypatch, tmp_path, sandbox):
    found = outcome(finding(), check="style")
    scripted, calls = run(monkeypatch, tmp_path, found, [], [])
    assert found.results[0].findings[0].proof == ""
    assert scripted.requests == [] and calls == []


def test_an_untrusted_pull_request_is_a_guess_and_nothing_is_written(
    monkeypatch, tmp_path, sandbox
):
    found = outcome(finding())
    scripted, calls = run(monkeypatch, tmp_path, found, [], [], trusted=False)
    assert found.results[0].findings[0].proof == "guess"
    assert scripted.requests == [] and calls == []


def test_without_a_sandbox_nothing_is_written_or_run(monkeypatch, tmp_path):
    import anka.execution.isolation as isolation

    monkeypatch.setattr(isolation, "isolation_available", lambda: False)
    found = outcome(finding())
    scripted, calls = run(monkeypatch, tmp_path, found, [], [])
    assert found.results[0].findings[0].proof == "guess"
    assert scripted.requests == [] and calls == []


def test_the_label_shows_in_the_console_and_in_the_comment(monkeypatch, tmp_path):
    from rich.console import Console

    proven = finding().__class__(**{**finding().__dict__, "proof": "proven"})
    text = review_pr._inline_body(proven)
    assert "**important** (proven)" in text
    buffer = Console(record=True, width=120, file=StringIO())
    review_pr.show_review(buffer, outcome(proven))
    assert "proven" in buffer.export_text()
