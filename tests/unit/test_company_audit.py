# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The audit log: a changed, cut off or torn line is said plainly, and no secret is written.

Who could abuse it: a model or a hostile file (its text is stored only as the value of one
short field, and a secret-looking value is hidden), someone who edits a line of the log, one who
cuts the end off, a process killed in the middle of a write, and an export that would overwrite
a file.
"""

import json

import pytest

from anka.company import audit

SECRET = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"


def _lines(root):
    return (audit.folder(root) / "log.jsonl").read_text(encoding="utf-8").splitlines()


def _write(root, lines):
    (audit.folder(root) / "log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    for number in range(3):
        audit.append(
            "tool",
            {"name": "read_file", "says": f"src/{number}.py", "answer": "done"},
            root=tmp_path,
        )
    return tmp_path


def test_a_fresh_log_is_whole(root):
    report = audit.check(root)
    assert report.ok and report.lines == 3


def test_an_empty_or_missing_log_is_whole(tmp_path):
    assert audit.check(tmp_path).ok


def test_each_line_follows_the_one_before(root):
    records = [json.loads(line) for line in _lines(root)]
    assert [record["n"] for record in records] == [1, 2, 3]
    assert records[0]["prev"] == audit.GENESIS
    assert records[1]["prev"] == records[0]["hash"] and records[2]["prev"] == records[1]["hash"]


def test_a_changed_line_is_named(root):
    lines = _lines(root)
    lines[1] = lines[1].replace("src/1.py", "src/9.py")
    _write(root, lines)
    report = audit.check(root)
    assert not report.ok
    assert any(problem.startswith("Line 2 was changed") for problem in report.problems)


def test_a_line_removed_from_the_middle_is_named(root):
    lines = _lines(root)
    _write(root, [lines[0], lines[2]])
    report = audit.check(root)
    assert not report.ok
    assert any("does not follow the line before it" in problem for problem in report.problems)


def test_lines_cut_off_at_the_end_are_named_through_the_head(root):
    lines = _lines(root)
    _write(root, lines[:2])
    report = audit.check(root)
    assert not report.ok
    assert any("lines were cut off at the end" in problem for problem in report.problems)


def test_a_missing_head_is_said_plainly(root):
    (audit.folder(root) / "head.json").unlink()
    report = audit.check(root)
    assert not report.ok
    assert any("head record is missing" in problem for problem in report.problems)


def test_a_head_left_behind_by_a_crash_is_not_a_false_alarm(root):
    # The newest line was written, then the process stopped before it moved the head.
    previous = json.loads(_lines(root)[1])
    head = audit.folder(root) / "head.json"
    head.write_text(json.dumps({"n": previous["n"], "hash": previous["hash"]}), encoding="utf-8")
    assert audit.check(root).ok


def test_a_torn_last_line_is_named_and_the_next_line_still_follows(root):
    with open(audit.folder(root) / "log.jsonl", "ab") as handle:
        handle.write(b'{"n":4,"time":1,"ki')  # The write stopped half way.
    report = audit.check(root)
    assert not report.ok
    assert any(problem.startswith("Line 4 cannot be read") for problem in report.problems)
    audit.append("tool", {"name": "after", "answer": "done"}, root=root)
    again = audit.check(root)
    assert not [p for p in again.problems if "Line 5" in p], again.problems
    assert again.lines == 4


def test_a_secret_looking_value_is_hidden_and_never_written(root):
    audit.append(
        "tool", {"name": "run_command", "says": f"echo {SECRET}", "answer": "done"}, root=root
    )
    text = (audit.folder(root) / "log.jsonl").read_text(encoding="utf-8")
    assert SECRET not in text
    assert "[hidden]" in text


def test_a_long_value_is_cut_to_the_limit(root):
    audit.append("tool", {"name": "x", "says": "a" * 5000, "answer": "done"}, root=root)
    record = json.loads(_lines(root)[-1])
    assert len(record["fields"]["says"]) <= audit.MAX_TEXT + 1


def test_a_list_of_values_is_refused_so_no_file_contents_get_in(root):
    with pytest.raises(TypeError):
        audit.append("tool", {"name": ["file contents here"]}, root=root)


@pytest.mark.parametrize("name", ["Bad Name", "../up", "x" * 31, "CAPS", ""])
def test_a_field_name_that_is_not_plain_is_refused(root, name):
    with pytest.raises(ValueError):
        audit.append("tool", {name: "x"}, root=root)


def test_a_kind_that_is_not_plain_is_refused(root):
    with pytest.raises(ValueError):
        audit.append("Not Plain", {}, root=root)


def test_export_writes_a_new_file_and_never_overwrites(root, tmp_path):
    target = tmp_path / "copy.jsonl"
    report = audit.export(target, root=root)
    assert report.ok and target.read_bytes() == (audit.folder(root) / "log.jsonl").read_bytes()
    with pytest.raises(FileExistsError):
        audit.export(target, root=root)


def test_export_says_when_the_log_is_already_broken(root, tmp_path):
    lines = _lines(root)
    lines[0] = lines[0].replace("read_file", "write_file")
    _write(root, lines)
    assert not audit.export(tmp_path / "broken.jsonl", root=root).ok


def test_a_failed_head_write_leaves_the_old_head_whole(root, monkeypatch):
    head = audit.folder(root) / "head.json"
    before = head.read_bytes()

    def broken(*args, **kwargs):
        raise OSError("disk gone")

    monkeypatch.setattr(audit, "atomic_write", broken)
    with pytest.raises(OSError):
        audit.append("tool", {"name": "more", "answer": "done"}, root=root)
    assert head.read_bytes() == before
