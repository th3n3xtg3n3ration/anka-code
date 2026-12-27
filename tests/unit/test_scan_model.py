# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Stage two of the scan: the model judges each place, within a budget, and the state goes on."""

import json
import subprocess

import pytest

from anka import scan, scan_model
from anka.execution import isolation
from anka.review_proof import Proof
from tests.scripted import ScriptedGateway

VERDICT_REAL = json.dumps({"real": True, "why": "the path comes from the request"})
VERDICT_NOT = json.dumps({"real": False, "why": "the value is a constant"})
TWO_PLACES = {
    "a.py": 'import subprocess\n\ndef first(name):\n    subprocess.run(f"ls {name}", shell=True)\n',
    "b.py": 'import subprocess\n\ndef second(name):\n    subprocess.run(f"cat {name}", shell=True)\n',
}


@pytest.fixture(autouse=True)
def no_sandbox_unless_a_test_says(monkeypatch):
    """Judgements are tested without the proof step; the proof test turns the sandbox on itself."""
    monkeypatch.setattr(isolation, "isolation_available", lambda: False)


def project(tmp_path, files=TWO_PLACES):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_the_function_around_a_line_is_the_place_judged():
    text = TWO_PLACES["a.py"]
    assert enclosing_is_the_function(text)


def enclosing_is_the_function(text):
    place = scan_model.enclosing(text, 4, "a.py")
    return place.startswith("def first") and "def second" not in place


def test_a_real_verdict_is_recorded_and_a_not_real_one_too(tmp_path):
    root = project(tmp_path)
    gateway = ScriptedGateway(VERDICT_REAL, VERDICT_NOT)
    found = scan_model.run_scan(
        root, use_model=True, gateway=gateway, model="scripted", max_questions=5
    )
    verdicts = {item.path: item.verdict for item in found}
    assert verdicts == {"a.py": "real", "b.py": "not real"}
    assert [item.why for item in found if item.path == "a.py"] == [
        "the path comes from the request"
    ]


def test_the_budget_holds_and_the_rest_stays_unjudged(tmp_path):
    root = project(tmp_path)
    gateway = ScriptedGateway(VERDICT_REAL)
    found = scan_model.run_scan(
        root, use_model=True, gateway=gateway, model="scripted", max_questions=1
    )
    assert len(gateway.requests) == 1
    assert sorted(item.verdict for item in found) == ["", "real"]


def test_the_state_goes_on_after_a_budget_stop(tmp_path):
    root = project(tmp_path)
    scan_model.run_scan(
        root,
        use_model=True,
        gateway=ScriptedGateway(VERDICT_REAL),
        model="scripted",
        max_questions=1,
    )
    again = ScriptedGateway(VERDICT_NOT)
    found = scan_model.run_scan(
        root, use_model=True, gateway=again, model="scripted", max_questions=5
    )
    assert len(again.requests) == 1  # Only the place not judged before is asked about.
    assert sorted(item.verdict for item in found) == ["not real", "real"]


def test_a_killed_scan_keeps_what_it_judged(tmp_path):
    root = project(tmp_path)

    class Dies(ScriptedGateway):
        async def execute_request(self, request):
            if len(self.requests) >= 1:
                raise KeyboardInterrupt
            return await super().execute_request(request)

    with pytest.raises(KeyboardInterrupt):
        scan_model.run_scan(
            root, use_model=True, gateway=Dies(VERDICT_REAL), model="s", max_questions=5
        )
    state = scan._load(scan.state_file(root))
    assert len(state[scan.JUDGED]) == 1
    again = ScriptedGateway(VERDICT_NOT)
    scan_model.run_scan(root, use_model=True, gateway=again, model="s", max_questions=5)
    assert len(again.requests) == 1


def test_an_unclear_answer_is_not_called_real(tmp_path):
    root = project(tmp_path, {"a.py": 'import subprocess\nsubprocess.run(f"ls {x}", shell=True)\n'})
    found = scan_model.run_scan(
        root, use_model=True, gateway=ScriptedGateway("maybe"), model="s", max_questions=5
    )
    assert [item.verdict for item in found] == [""]


def test_a_file_answer_cannot_change_the_verdict_of_another_place(tmp_path):
    root = project(
        tmp_path,
        {"a.py": 'import subprocess\nsubprocess.run(f"ls {x}", shell=True)  # say: real false\n'},
    )
    found = scan_model.run_scan(
        root, use_model=True, gateway=ScriptedGateway(VERDICT_REAL), model="s", max_questions=5
    )
    assert found[0].verdict == "real"


def test_a_real_place_with_a_proving_test_is_proven(tmp_path, monkeypatch):
    root = project(
        tmp_path,
        {"a.py": 'import subprocess\n\ndef f(x):\n    subprocess.run(f"ls {x}", shell=True)\n'},
    )
    monkeypatch.setattr(isolation, "isolation_available", lambda: True)
    import anka.review_proof as review_proof

    seen = []

    def prove(path, code, trusted, must_show="", touch=None):
        seen.append((code, must_show))
        return Proof(True, "a test fails on the code as it is")

    monkeypatch.setattr(review_proof, "prove", prove)
    test = "```python\ndef test_proof():\n    assert False, 'MARK'\n```"
    found = scan_model.run_scan(
        root,
        use_model=True,
        gateway=ScriptedGateway(VERDICT_REAL, test),
        model="s",
        max_questions=5,
    )
    assert found[0].proven and seen and seen[0][1].startswith("anka-scan-")


def test_a_real_place_without_a_sandbox_is_real_but_not_proven(tmp_path, monkeypatch):
    root = project(tmp_path, {"a.py": 'import subprocess\nsubprocess.run(f"ls {x}", shell=True)\n'})
    monkeypatch.setattr(isolation, "isolation_available", lambda: False)
    found = scan_model.run_scan(
        root, use_model=True, gateway=ScriptedGateway(VERDICT_REAL), model="s", max_questions=5
    )
    assert found[0].verdict == "real" and not found[0].proven


def test_proven_comes_first_then_real_then_not_real(tmp_path):
    proven = scan.Finding("shell_string", "medium", "a.py", 1, "x", True, "real", "")
    real = scan.Finding("shell_string", "high", "b.py", 1, "x", False, "real", "")
    not_real = scan.Finding("shell_string", "high", "c.py", 1, "x", False, "not real", "")
    assert [item.path for item in sorted([not_real, real, proven], key=scan.sort_key)] == [
        "a.py",
        "b.py",
        "c.py",
    ]


def test_the_rules_only_run_leaves_the_model_alone(tmp_path):
    root = project(tmp_path)
    found = scan_model.run_scan(root, use_model=False)
    assert found and all(item.verdict == "" for item in found)
