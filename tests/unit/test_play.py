# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Kept page tests: written where people can read them, run again without a model."""

import importlib
import subprocess

import pytest
from typer.testing import CliRunner

from anka.agent import AgentEvents, pages, play
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore

BROWSER = pages.find_browser()
main = importlib.import_module("anka.cli.main")


def _steps():
    return play.parse(
        [
            {"action": "type", "target": "Name", "text": "Ada"},
            {"action": "click", "target": "Save", "nth": 1},
            {"action": "expect", "expect": "text", "target": "Saved Ada"},
        ]
    )


def test_a_kept_test_is_plain_json_and_reads_back_as_the_same_steps(tmp_path):
    path = play.save(tmp_path, "login-flow", "form.html", 390, _steps())
    assert path == tmp_path / ".anka" / "plays" / "login-flow.json"
    text = path.read_text(encoding="utf-8")
    assert '"action": "type"' in text and '"target": "Name"' in text
    saved = play.load(tmp_path, "login-flow")
    assert saved.page == "form.html" and saved.width == 390
    assert [step.said() for step in saved.steps] == [step.said() for step in _steps()]
    assert play.names(tmp_path) == ["login-flow"]


def test_a_bad_name_or_a_missing_test_is_said_plainly(tmp_path):
    with pytest.raises(play.PlayError, match="lower-case"):
        play.save(tmp_path, "../escape", "form.html", 800, _steps())
    with pytest.raises(play.PlayError, match="no test named"):
        play.load(tmp_path, "missing")
    with pytest.raises(play.PlayError, match="no page was played"):
        play.last(tmp_path)


def test_the_last_page_run_is_kept_for_save(tmp_path):
    play.keep_last(tmp_path, "form.html", 800, _steps())
    saved = play.last(tmp_path)
    assert saved.page == "form.html" and len(saved.steps) == 3


def test_a_secret_step_is_not_told_in_the_answer():
    step = play.Step(action="type", target="Password", text="made-up-1", secret=True)
    assert "made-up-1" not in step.said()


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_keep_as_saves_a_passing_run_and_refuses_a_failing_one(tmp_path):
    (tmp_path / "form.html").write_text(
        '<!DOCTYPE html><html><body><input aria-label="Name" value="">'
        "<button onclick=\"document.body.insertAdjacentText('beforeend', 'Saved ' + "
        "document.querySelector('input').value)\">Save</button></body></html>",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    box = Toolbox(tmp_path, AgentEvents())
    box.browser = BROWSER
    turn = TurnContext("auto", CheckpointStore(tmp_path, tmp_path.parent / "state").begin("t"))
    passing = [
        {"action": "type", "target": "Name", "text": "Ada"},
        {"action": "click", "target": "Save"},
        {"action": "expect", "expect": "text", "target": "Saved Ada"},
    ]
    outcome = await box._use_page({"path": "form.html", "steps": passing, "keep_as": "ada"}, turn)
    assert "Kept as .anka/plays/ada.json" in outcome.content
    assert play.names(tmp_path) == ["ada"]
    failing = [{"action": "expect", "expect": "text", "target": "Nothing"}]
    outcome = await box._use_page(
        {"path": "form.html", "steps": failing, "keep_as": "broken"}, turn
    )
    assert "Not kept as a test" in outcome.content
    assert play.names(tmp_path) == ["ada"]


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_the_command_saves_the_last_run_and_runs_it_again(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "form.html").write_text(
        '<!DOCTYPE html><html><body><input aria-label="Name" value="">'
        "<button onclick=\"document.body.insertAdjacentText('beforeend', 'Saved ' + "
        "document.querySelector('input').value)\">Save</button></body></html>",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    monkeypatch.chdir(project)
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    play.keep_last(
        project,
        "form.html",
        800,
        play.parse(
            [
                {"action": "type", "target": "Name", "text": "Ada"},
                {"action": "click", "target": "Save"},
                {"action": "expect", "expect": "text", "target": "Saved Ada"},
            ]
        ),
    )
    runner = CliRunner()
    saved = runner.invoke(main.app, ["play", "save", "ada"])
    assert saved.exit_code == 0 and "Kept as .anka/plays/ada.json" in saved.output
    passed = runner.invoke(main.app, ["play"])
    assert passed.exit_code == 0, passed.output
    assert "ok   1. type" in passed.output and "Test ada:" in passed.output
    (project / "form.html").write_text(
        "<!DOCTYPE html><html><body><p>Nothing to save here</p></body></html>", encoding="utf-8"
    )
    failed = runner.invoke(main.app, ["play", "ada"])
    assert failed.exit_code == 1
    assert "FAIL" in failed.output
    assert (tmp_path / "config" / "plays" / "ada.png").is_file()


def test_the_command_says_when_nothing_is_kept(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main.app, ["play"])
    assert result.exit_code == 0 and "No page tests are kept" in result.output
    result = CliRunner().invoke(main.app, ["play", "save", "x"])
    assert result.exit_code == 1 and "no page was played" in result.output


def test_a_press_of_a_played_step_is_kept_with_the_step_for_the_watch_view(monkeypatch):
    """The press a played click makes is written with its step, so the window can show it there."""
    from anka.agent import play

    told = []

    def fake_press(client, x, y, sink=None, name="", width=0, height=0):
        sink(
            {
                "kind": "click",
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "name": name,
                "text": "",
                "at": 1.0,
            }
        )

    monkeypatch.setattr(play.pointer, "press_at", fake_press)
    acts = []
    play._click(object(), 10, 20, acts, {"name": "Go", "width": 30, "height": 12})
    told.extend(acts)
    assert told and told[0]["name"] == "Go" and told[0]["width"] == 30
