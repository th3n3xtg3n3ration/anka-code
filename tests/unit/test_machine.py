# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka run` for programs: events, exit codes, a time limit, an answer in a given shape."""

import asyncio
import io
import json
import os
import stat

import pytest
from typer.testing import CliRunner

from anka.cli.machine import EventStream, known_secrets
from anka.cli.main import app
from anka.execution.changes import FileChange
from anka.execution.followup import KEPT_TASKS, GoneError, LastTask, kept, recall, remember
from anka.execution.schema import mismatches, not_checkable, read_reply
from anka.execution.validation import ValidationReport, WorkspaceValidator
from anka.workspace import config_root
from tests.scripted import ScriptedGateway
from tests.unit.test_unattended import FAILED, FIX, OLD, PASSED, project  # noqa: F401

SHAPE = {
    "type": "object",
    "properties": {"summary": {"type": "string"}, "risk": {"enum": ["low", "high"]}},
    "required": ["summary"],
    "additionalProperties": False,
}


class SlowGateway(ScriptedGateway):
    async def execute_request(self, request):
        await asyncio.sleep(30)


@pytest.fixture
def run(project, monkeypatch):  # noqa: F811
    """Call `anka run` with a scripted model; return the exit code, the lines, and the rest."""
    try:
        runner = CliRunner(mix_stderr=False)
    except TypeError:  # Newer versions always keep the two apart.
        runner = CliRunner()

    def call_it(*arguments, replies=(), tests=PASSED, gateway=None, cost_usd=0.0):
        model = gateway or ScriptedGateway(*replies, cost_usd=cost_usd)
        monkeypatch.setattr("anka.execution.autonomous.AIGateway", lambda **_kwargs: model)
        report = ValidationReport(tests, "scripted", ["pytest"], "calc.py: boom")
        monkeypatch.setattr(WorkspaceValidator, "validate", lambda _self, *_a, **_k: report)
        result = runner.invoke(app, ["run", *arguments, "--root", str(project)])
        events = "--events" in arguments
        lines = [json.loads(line) for line in result.stdout.splitlines()] if events else []
        return result, lines, model

    return call_it


def test_every_line_is_an_event_and_nothing_else_gets_there(run, project, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DEPLOY_TOKEN", "tok-1234567890")

    def answer(request):
        print("a stray line")
        request.on_stream("start", "scripted")
        for piece in ("<think>hm</think>The key is ", "tok-1234567890."):
            request.on_stream("text", piece)
        return "The key is tok-1234567890."

    result, lines, _model = run(
        "Implement add", "--events", "--approval-mode", "Plan", replies=[FIX, answer]
    )
    assert result.exit_code == 0, result.stderr
    kinds = [line["type"] for line in lines]
    assert kinds[0] == "start" and kinds[-1] == "result" and kinds.count("result") == 1
    assert {"tool_start", "tool_end", "text", "message", "tests", "working"} <= set(kinds)
    start, end = lines[0], lines[-1]
    assert (start["v"], start["model"], start["approval_mode"]) == (1, "scripted", "Plan")
    assert len(start["task_id"]) == 16 and end["task_id"] == start["task_id"]
    assert (end["status"], end["is_error"], end["exit_code"]) == ("planned", False, 0)
    assert end["files"] == ["calc.py"] and "+    return a + b" in end["diff"]
    assert end["failure"] is None and end["structured"] is None
    calls = [line for line in lines if line["type"] in {"tool_start", "tool_end"}]
    assert [(c["type"], c["name"], c["id"]) for c in calls] == [
        ("tool_start", "read_file", 1),
        ("tool_end", "read_file", 1),
        ("tool_start", "edit_file", 2),
        ("tool_end", "edit_file", 2),
    ]
    assert calls[0]["arguments"] == {"path": "calc.py"} and "return 0" in calls[1]["result"]
    assert calls[1]["failed"] is False and calls[1]["result_truncated"] is False
    tests = next(line for line in lines if line["type"] == "tests")
    assert (tests["status"], tests["commands"]) == ("passed", ["pytest"])
    # Neither the reasoning nor a secret of the environment, in pieces or as a whole.
    assert "tok-1234567890" not in result.stdout and "hm" not in result.stdout
    assert [line["text"] for line in lines if line["type"] == "message"] == ["The key is [secret]."]
    assert "a stray line" not in result.stdout and "a stray line" in result.stderr
    assert (project / "calc.py").read_text() == OLD


def test_secrets_are_known_by_the_name_of_their_variable(monkeypatch):
    names = ("OPENAI_API_KEY", "AUTHTOKEN", "AWS_SECRET_ACCESS_KEY", "DB_PASSWORD")
    for name in (*names, "KEYBOARD_LAYOUT", "SHORT_KEY"):
        monkeypatch.setenv(name, "abc" if name == "SHORT_KEY" else f"value-of-{name}")
    found = known_secrets()
    assert {f"value-of-{name}" for name in names} <= set(found)
    assert "value-of-KEYBOARD_LAYOUT" not in found and "abc" not in found
    stream = EventStream(io.StringIO(), found)
    stream.send(
        "notice", text="x value-of-DB_PASSWORD y", more={"value-of-AUTHTOKEN": [float("nan")]}
    )
    assert json.loads(stream.out.getvalue()) == {
        "type": "notice",
        "text": "x [secret] y",
        "more": {"[secret]": [None]},
    }


def test_long_texts_are_cut_and_odd_values_stay_json(run):
    long = "x" * 9_000
    result, lines, _model = run(
        "Write it",
        "--events",
        "--approval-mode",
        "Plan",
        replies=[("write_file", {"path": "big.txt", "content": long}), "Done ş\u2028."],
    )
    assert result.exit_code == 0 and result.stdout.isascii()
    started = next(line for line in lines if line["type"] == "tool_start")
    assert len(started["arguments"]["content"]) == 2_001
    assert lines[-1]["text"] == "Done ş\u2028." and long in lines[-1]["diff"]


@pytest.mark.parametrize(
    "options, how, code, failure",
    [
        (["--approval-mode", "Autonomous"], {"tests": FAILED}, 3, "tests"),
        (["--approval-mode", "Plan", "--budget", "0.5"], {"cost_usd": 1.0}, 4, "budget"),
        ([], {}, 5, "declined"),
        (["--continue", "--task", "0123456789abcdef"], {}, 1, "error"),
        (["--continue", "--task", "../../../etc/passwd"], {}, 1, "error"),
        (["--timeout", "0.3"], {"gateway": SlowGateway()}, 7, "timeout"),
    ],
)
def test_each_kind_of_end_has_its_exit_code(run, project, monkeypatch, options, how, code, failure):  # noqa: F811
    async def nobody(_prompt):
        return "n"

    monkeypatch.setattr("anka.cli.main._ask_terminal", nobody)
    replies = [FIX, "Done.", "Again.", "Again.", "Again."]
    result, lines, _model = run("Implement add", "--events", *options, replies=replies, **how)
    end = lines[-1]
    assert (result.exit_code, end["exit_code"], end["failure"]) == (code, code, failure)
    assert end["is_error"] is True and end["status"] in {"failed", "cancelled"}
    assert (project / "calc.py").read_text() == OLD
    # Without --events the code is the same.
    plain, _lines, _model = run("Implement add", "--json", *options, replies=replies, **how)
    assert plain.exit_code == code and json.loads(plain.stdout)["failure"] == failure


def test_a_failure_while_tidying_up_is_still_a_timeout(run):
    class Clumsy(ScriptedGateway):
        async def execute_request(self, request):
            try:
                await asyncio.sleep(30)
            finally:
                raise PermissionError("a file is still open")

    result, lines, _model = run("Implement add", "--events", "--timeout", "0.3", gateway=Clumsy())
    assert (result.exit_code, lines[-1]["failure"]) == (7, "timeout")


@pytest.mark.parametrize(
    "options",
    [["--json", "--events"], ["--events", "--timeout", "0"], ["--events", "--output-schema", "no"]],
)
def test_bad_input_ends_with_2_and_prints_no_event(run, options):
    result, lines, model = run("Implement add", *options, replies=["Never asked."])
    assert result.exit_code == 2 and lines == [] and model.requests == []


def test_the_answer_comes_in_the_asked_shape_after_one_repair(run, project, tmp_path):  # noqa: F811
    place = tmp_path / "shape.json"
    place.write_text(json.dumps(SHAPE), encoding="utf-8")
    options = ["--events", "--approval-mode", "Autonomous", "--output-schema", str(place)]
    good = '```json\n{"summary": "add works", "risk": "low"}\n```'
    result, lines, model = run(
        "Implement add", *options, replies=[FIX, "Done.", '{"summary": 5, "more": 1}', good]
    )
    assert result.exit_code == 0, lines[-1]
    assert lines[-1]["structured"] == {"summary": "add works", "risk": "low"}
    assert lines[-1]["status"] == "applied" and lines[-1]["requests"] == 4
    repair = model.requests[-1]
    assert "$.summary: expected string, got number" in repair.prompt and not repair.tools
    assert "$: more is not allowed" in repair.prompt and "Implement add" in repair.prompt


def test_an_answer_that_never_fits_fails_before_anything_is_written(run, project, tmp_path):  # noqa: F811
    place = tmp_path / "shape.json"
    place.write_text(json.dumps(SHAPE), encoding="utf-8")
    options = ["--events", "--approval-mode", "Autonomous", "--output-schema", str(place)]
    result, lines, model = run(
        "Implement add", *options, replies=[FIX, "Done.", "Sorry, no JSON.", '{"risk": "odd"}']
    )
    end = lines[-1]
    assert (result.exit_code, end["failure"], end["structured"]) == (8, "schema", None)
    assert "$: summary is missing" in end["error"] and "nothing was applied" in end["error"]
    assert (project / "calc.py").read_text() == OLD and len(model.requests) == 4


def test_a_schema_that_cannot_be_checked_in_full_is_refused(run, tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "300")  # The message is in a box; a narrow one cuts it.
    place = tmp_path / "shape.json"
    place.write_text('{"type": "string", "pattern": "^a"}', encoding="utf-8")
    result, lines, model = run("Hi", "--events", "--output-schema", str(place), replies=["x"])
    assert result.exit_code == 2 and lines == [] and model.requests == []
    assert "pattern is not supported" in " ".join(result.stderr.replace("│", " ").split())


@pytest.mark.parametrize(
    "value, schema, problem",
    [
        (1, {"type": "integer"}, ""),
        (1.0, {"type": "integer"}, ""),
        (1.5, {"type": "integer"}, "expected integer, got number"),
        (True, {"type": "integer"}, "expected integer, got boolean"),
        (True, {"type": "number"}, "expected number, got boolean"),
        (None, {"type": ["string", "null"]}, ""),
        ([], {"type": ["string", "null"]}, "expected string or null, got array"),
        ({"a": 1}, {"required": ["a", "b"]}, "$: b is missing"),
        ({"a": 1}, {"properties": {"a": {"type": "string"}}}, "$.a: expected string"),
        ({"a": 1}, {"additionalProperties": False}, "$: a is not allowed"),
        ({"a": 1}, {"additionalProperties": {"type": "string"}}, "$.a: expected string"),
        ({"a": 1}, {"properties": {"a": {}}, "additionalProperties": False}, ""),
        (["x", 2], {"items": {"type": "string"}}, "$[1]: expected string, got number"),
        ("c", {"enum": ["a", "b"]}, '$: must be one of ["a", "b"]'),
        (1, {"enum": [True]}, "must be one of [true]"),
        (1, {"const": 1.0}, ""),
        ("a", {"const": "b"}, '$: must be "b"'),
        (3, {"minimum": 4}, "$: minimum is 4"),
        ("abc", {"maxLength": 2}, "$: maxLength is 2"),
        ([], {"minItems": 1}, "$: minItems is 1"),
        ("abc", {"minItems": 5, "minimum": 9}, ""),
    ],
)
def test_values_are_checked_against_the_common_keywords(value, schema, problem):
    assert not_checkable(schema) == []
    found = mismatches(value, schema)
    assert (problem in found[0]) if problem else found == [], found


@pytest.mark.parametrize(
    "schema, problem",
    [
        ({"oneOf": []}, "$: oneOf is not supported"),
        ({"properties": {"a": {"$ref": "#"}}}, "$.a: $ref is not supported"),
        ({"items": [{"type": "string"}]}, "$[]: a schema must be an object"),
        ({"type": "text"}, "$: type must name"),
        ({"required": "a"}, "$: required must be a list of names"),
        ({"minimum": "1"}, "$: minimum must be a number"),
        ([], "$: a schema must be an object"),
    ],
)
def test_what_cannot_be_checked_is_named(schema, problem):
    assert any(problem in found for found in not_checkable(schema))


def test_only_real_json_is_read():
    assert read_reply('```json\n{"a": [1]}\n```') == {"a": [1]} and read_reply(" 3 ") == 3
    for text in ("NaN", '{"a": Infinity}', "Here: {}", ""):
        with pytest.raises(ValueError):
            read_reply(text)


def test_each_recent_task_can_be_continued_and_old_ones_go(project, monkeypatch):  # noqa: F811
    tasks = [LastTask([f"request {i}"], "ok", [FileChange("a.py", None, b"x")]) for i in range(10)]
    for number, task in enumerate(tasks, start=1):
        assert remember(project, task)
        os.utime(_place(project, task.id), ns=(number * 10**9, number * 10**9))
    newest = [task.id for task in reversed(tasks)]
    assert kept(project) == newest[:KEPT_TASKS] and recall(project).id == newest[0]
    assert recall(project, newest[3]).requests == ["request 6"]
    for gone in (newest[-1], "x" * 16, f"../{newest[0]}", newest[0] + "\n", newest[0].upper()):
        with pytest.raises(GoneError, match="not among the recent tasks"):
            recall(project, gone)
    for place in _place(project, newest[0]).parent.iterdir():
        assert os.name == "nt" or stat.S_IMODE(place.stat().st_mode) == 0o600
    # Together they have a size limit too; the newest always stays.
    monkeypatch.setattr("anka.execution.followup.MAX_ALL_BYTES", 200)
    assert remember(project, tasks[0]) and kept(project) == [tasks[0].id]
    # One that is too large is not kept, and no older one is taken for the last.
    monkeypatch.setattr("anka.execution.followup.MAX_KEPT_BYTES", 0)
    assert not remember(project, LastTask(["big"], "ok", [FileChange("a.py", None, b"x")]))
    with pytest.raises(RuntimeError, match="no earlier task"):
        recall(project)
    assert recall(project, tasks[0].id).requests == ["request 0"]


def _place(project, name):  # noqa: F811
    [folder] = [place for place in (config_root() / "last-tasks").iterdir() if place.is_dir()]
    return folder / f"{name}.json"


def test_the_one_task_of_an_older_version_is_still_found(project):  # noqa: F811
    task = LastTask(["old"], "ok", [])
    assert remember(project, task)
    new = _place(project, task.id)
    old = new.parent.with_suffix(".json")
    old.write_bytes(new.read_bytes())
    for place in new.parent.iterdir():
        place.unlink()
    assert recall(project).id == task.id == recall(project, task.id).id
    assert remember(project, LastTask(["new"], "ok", [])) and not old.exists()


def test_a_secret_split_over_two_fragments_is_hidden_whole():
    import io

    from anka.cli.machine import EventStream, EventView

    class Held(EventView):
        text = property(lambda self: self._held)

    out = io.StringIO()
    view = Held.__new__(Held)
    view.events = EventStream(out, ["tok-1234567890"])
    view._held, view._sent, view._calls, view._count = "", "", {}, 0
    for piece in ["The key is tok-12345", "67890 and more words to pass the hold-back"]:
        view._held += piece
        view._release(final=False)
    view._release(final=True)
    sent = out.getvalue()
    assert "tok-1234567890" not in sent and "tok-12345" not in sent
    assert "[secret]" in sent


def test_every_failure_has_a_code_of_its_own_and_is_documented():
    from pathlib import Path

    from anka.cli import machine
    from anka.execution.autonomous import FAILURES

    codes = list(machine.EXIT_CODES.values())
    assert len(set(codes)) == len(codes) and 0 not in codes and machine.BAD_INPUT not in codes
    guide = (Path(__file__).resolve().parents[2] / "docs" / "usage.md").read_text(encoding="utf-8")
    for failure in [name for _kind, name in FAILURES] + ["declined", "interrupted"]:
        assert failure in machine.EXIT_CODES, failure
        row = f"| {machine.EXIT_CODES[failure]} |"
        assert any(line.startswith(row) for line in guide.splitlines()), failure


@pytest.mark.parametrize(
    "failure, code",
    [("interrupted", 9), ("tests", 3), ("", 1), ("unknown kind", 1)],
)
def test_exit_code_of_an_outcome_is_its_failure_or_1(failure, code):
    from anka.cli.machine import exit_code
    from anka.execution.autonomous import TaskOutcome

    assert exit_code(TaskOutcome(status="failed", failure=failure)) == code
    assert exit_code(TaskOutcome(status="applied")) == 0


def test_a_missing_model_has_its_own_exit_code():
    from anka.cli.machine import EXIT_CODES
    from anka.execution.autonomous import FAILURES
    from anka.gateway.router import NoProviderError

    assert (NoProviderError, "no_model") in FAILURES
    assert EXIT_CODES["no_model"] == 10
    assert EXIT_CODES["no_model"] not in (0, 1, 2)
