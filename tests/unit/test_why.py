# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which request wrote a line: origin kept through moves, undo forgets, failures stay quiet."""

import shutil
import subprocess

import pytest

from anka.agent.choices import Choice
from anka.execution import why
from anka.execution.checkpoint import CheckpointStore
from tests.unit.test_agent import GOOD_EDIT, MODEL, YES, make, project  # noqa: F401


def run_request(root, request, writes, *, proof=None, choices=()):
    """Do one request that writes files the way the tools do, and keep its record."""
    point = CheckpointStore(root).begin(request)
    for relative, text in writes.items():
        point.write(relative, None if text is None else text.encode("utf-8"))
    point.finish()
    why.remember(
        root,
        point,
        session="session-1",
        turn="turn-1",
        request=request,
        model="model-a",
        proof=proof or why.proof_of(None),
        choices=list(choices),
    )
    return point.id


def origin(root, target):
    """The request text that wrote the line, or the kind when no request does."""
    answer = why.explain(root, target)[0]
    if answer.kind == "request":
        return answer.record["request"]
    return answer.kind


def test_a_line_names_the_request_that_wrote_it(tmp_path):
    run_request(
        tmp_path, "add a loader", {"a.py": "def run():\n    data = load()\n    return data\n"}
    )
    run_request(
        tmp_path,
        "add a saver",
        {"a.py": "def run():\n    data = load()\n    save(data)\n    return data\n"},
    )
    assert origin(tmp_path, "a.py:2") == "add a loader"
    assert origin(tmp_path, "a.py:3") == "add a saver"


def test_moves_and_edits_elsewhere_keep_the_origin(tmp_path):
    run_request(
        tmp_path, "add a loader", {"a.py": "def run():\n    data = load()\n    return data\n"}
    )
    run_request(
        tmp_path,
        "add helper above",
        {
            "a.py": "def helper():\n    return 42\n\ndef run():\n    data = load()\n    return data\n"
        },
    )
    run_request(
        tmp_path,
        "rename the result",
        {
            "a.py": "def helper():\n    return 42\n\ndef run():\n    data = load()\n    return data + 1\n"
        },
    )
    assert origin(tmp_path, "a.py:5") == "add a loader"
    assert origin(tmp_path, "a.py:1") == "add helper above"


def test_a_moved_block_is_still_attributed(tmp_path):
    run_request(tmp_path, "first", {"a.py": "x_one = compute_one()\ny_two = compute_two()\n"})
    run_request(
        tmp_path,
        "second",
        {"a.py": "y_two = compute_two()\nz_three = compute_three()\nx_one = compute_one()\n"},
    )
    assert origin(tmp_path, "a.py:1") == "first"
    assert origin(tmp_path, "a.py:2") == "second"
    assert origin(tmp_path, "a.py:3") == "first"


def test_a_short_line_is_not_sure_without_its_neighbours(tmp_path):
    run_request(tmp_path, "first", {"a.py": "a_value = 1\n}\n"})
    run_request(tmp_path, "second", {"a.py": "a_value = 1\n}\nb_value = 2\n}\n"})
    bare = why.explain(tmp_path, "a.py:2")[0]
    assert bare.kind == "unsure"
    assert origin(tmp_path, "a.py:3") == "second"
    assert why.explain(tmp_path, "a.py:4")[0].kind == "unsure"


def test_a_short_line_written_twice_in_one_place_is_not_sure(tmp_path):
    run_request(tmp_path, "first", {"a.py": "a_value = 1\n}\nb_value = 2\n"})
    run_request(tmp_path, "removed", {"a.py": "a_value = 1\nb_value = 2\n"})
    run_request(tmp_path, "second", {"a.py": "a_value = 1\n}\nb_value = 2\n"})
    assert why.explain(tmp_path, "a.py:2")[0].kind == "unsure"


def test_a_line_with_no_record_is_not_sure(tmp_path):
    (tmp_path / "a.py").write_text("hand_typed = 1\n", encoding="utf-8")
    assert why.explain(tmp_path, "a.py:1")[0].kind == "unsure"


def test_undone_request_is_not_named(tmp_path):
    run_request(tmp_path, "keep", {"a.py": "first_line = 1\n"})
    run_request(tmp_path, "gone", {"a.py": "first_line = 1\nsecond_line = 2\n"})
    CheckpointStore(tmp_path).undo()
    assert origin(tmp_path, "a.py:1") == "keep"
    run_request(tmp_path, "typed again", {"a.py": "first_line = 1\nsecond_line = 2\n"})
    assert origin(tmp_path, "a.py:2") == "typed again"
    text = "\n".join(why.lines_for(tmp_path, "a.py:1-2"))
    assert "gone" not in text


def test_broken_record_line_is_skipped(tmp_path):
    run_request(tmp_path, "first", {"a.py": "keep_me = 1\n"})
    record = why._file(tmp_path)
    with record.open("ab") as handle:
        handle.write(b"{not json\n\xff\xfe\n")
    assert origin(tmp_path, "a.py:1") == "first"


def test_tests_and_choices_are_shown(tmp_path):
    proof = {"tests": "passed", "reason": "", "commands": ["pytest -q"]}
    choice = Choice("empty value?", "treated as not set", "kept as text", "a.py", 1)
    run_request(tmp_path, "add a flag", {"a.py": "flag = None\n"}, proof=proof, choices=[choice])
    text = "\n".join(why.lines_for(tmp_path, "a.py:1"))
    assert "passed (pytest -q)" in text
    assert "treated as not set (other option: kept as text)" in text


def test_secrets_and_length_are_limited_in_the_record(tmp_path):
    long_request = "use key sk-ant-abcdefghijklmnop " + "x" * 400
    run_request(tmp_path, long_request, {"a.py": "value = 1\n"})
    stored = why._load(tmp_path)[0]["request"]
    assert "abcdefghijklmnop" not in stored
    assert len(stored) <= why.MAX_REQUEST


def test_parse_target_reads_a_line_or_a_range():
    assert why.parse_target("app.py:12") == ("app.py", 12, 12)
    assert why.parse_target("src\\a.py:10-20") == ("src/a.py", 10, 20)
    for bad in ("app.py", "app.py:0", "app.py:20-10", ":3", "app.py:x"):
        with pytest.raises(ValueError):
            why.parse_target(bad)


def test_failures_are_swallowed(tmp_path, monkeypatch):
    class Broken:
        id = "x"

        @property
        def changed(self):
            raise OSError("disk gone")

    why.remember(
        tmp_path, Broken(), session="s", turn="t", request="r", model="m", proof={}, choices=[]
    )
    blocked = why.folder()
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("not a folder", encoding="utf-8")
    run_request(tmp_path, "still runs", {"a.py": "ok = 1\n"})
    why.mark_undone(tmp_path, "anything")


def test_the_record_stays_under_its_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(why, "MAX_BYTES", 4_000)
    for number in range(30):
        run_request(tmp_path, f"request {number}", {"a.py": f"value_{number} = {number}\n" * 3})
    size = why._file(tmp_path).stat().st_size
    assert size <= 4_000
    assert origin(tmp_path, "a.py:1") == "request 29"
    kept = [item["request"] for item in why._load(tmp_path)]
    assert kept[0] == "request 29"
    assert "request 0" not in kept


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_lines_from_before_anka_name_the_commit(tmp_path):
    def git(*args):
        subprocess.run(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Old Hand",
                "-c",
                "user.email=old@example.invalid",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True, capture_output=True)
    (tmp_path / "a.py").write_text("committed_line = 1\n", encoding="utf-8")
    git("add", "a.py")
    git("commit", "-q", "-m", "start")
    (tmp_path / "a.py").write_text("committed_line = 1\nnot_committed = 2\n", encoding="utf-8")
    first = why.explain(tmp_path, "a.py:1")[0]
    assert first.kind == "before"
    assert first.author == "Old Hand"
    assert why.explain(tmp_path, "a.py:2")[0].kind == "unsure"
    assert "old@example.invalid" not in "\n".join(why.lines_for(tmp_path, "a.py:1-2"))


def test_large_change_is_recorded_quickly(tmp_path):
    import time

    text = "".join(f"value_{number} = compute({number}, 'x')\n" for number in range(20_000))
    started = time.perf_counter()
    run_request(tmp_path, "big change", {"big.py": text})
    assert time.perf_counter() - started < 5
    assert origin(tmp_path, "big.py:20000") == "big change"


async def test_a_finished_turn_is_remembered_by_the_engine(project):  # noqa: F811
    agent, _gateway, _events = make(project, GOOD_EDIT, "Fixed.", answers=[YES])
    report = await agent.run("make the total sum the items", model=MODEL)
    assert report.changed == ["cart.py"]
    text = "\n".join(why.lines_for(project, "cart.py:2"))
    assert "make the total sum the items" in text
    assert f"model {MODEL}" in text


async def test_the_slash_command_prints_the_same_lines(tmp_path):
    from types import SimpleNamespace

    from anka.cli.shell import AnkaInteractiveShell

    run_request(tmp_path, "add a flag", {"a.py": "flag = None\n"})
    printed = []
    stub = SimpleNamespace(
        agent=SimpleNamespace(root_path=tmp_path),
        console=SimpleNamespace(print=lambda text, **_: printed.append(text)),
    )
    await AnkaInteractiveShell._command_why(stub, "a.py:1")
    assert "add a flag" in "\n".join(printed)
