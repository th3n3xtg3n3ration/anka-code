# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Trajectory files: what is kept, how secrets stay out, how the file is protected and read."""

import json
import os
import re
import stat
import subprocess

import pytest
from typer.testing import CliRunner

from anka.cli.config import ConfigManager
from anka.cli.main import app
from anka.execution import trajectory as trajectory_module
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.trajectory import Trajectory, read_steps
from tests.scripted import MODEL, ScriptedGateway, call

FIX = call("edit_file", path="m.py", old_text="return 1", new_text="return 1 if x > 0 else -1")
SECRET = "sk-test-0123456789abcdef"


@pytest.fixture
def signs(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "m.py").write_text("def sign(x):\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def lines_of(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_trajectory_is_never_written_through_a_link(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    link = tmp_path / "steps.jsonl"
    link.symlink_to(victim)
    with pytest.raises(ValueError, match="symbolic link"):
        Trajectory.create(link)
    assert victim.read_text(encoding="utf-8") == "keep"


def test_a_trajectory_needs_an_existing_folder_and_a_file(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        Trajectory.create(tmp_path / "missing" / "steps.jsonl")
    (tmp_path / "folder").mkdir()
    with pytest.raises(ValueError, match="not a file"):
        Trajectory.create(tmp_path / "folder")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such modes")
def test_a_file_with_other_content_is_never_emptied(tmp_path):
    source = tmp_path / "main.py"
    source.write_text("print('my work')\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a trajectory"):
        Trajectory.create(source)
    assert source.read_text(encoding="utf-8") == "print('my work')\n"
    result = CliRunner().invoke(app, ["run", "fix it", "--trajectory", str(source)])
    # A long folder name breaks the line in the middle, colors and frame included.
    plain = re.sub(r"(?:\x1b\[[0-9;]*m|[│\s])+", " ", result.output)
    assert result.exit_code == 2 and "not a trajectory" in plain
    assert source.read_text(encoding="utf-8") == "print('my work')\n"


def test_an_earlier_trajectory_or_an_empty_file_may_be_replaced(tmp_path):
    old = tmp_path / "old.jsonl"
    writer = Trajectory.create(old)
    writer.write("task", text="first")
    writer.close()
    again = Trajectory.create(old)  # Its first line is a trajectory record.
    again.write("task", text="second")
    again.close()
    assert [item["text"] for item in lines_of(old)] == ["second"]
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    Trajectory.create(empty).close()


def test_a_trajectory_file_is_private_even_when_it_existed_before(tmp_path):
    path = tmp_path / "steps.jsonl"
    earlier = Trajectory.create(path)
    earlier.write("notice", text="old")
    earlier.close()
    path.chmod(0o644)
    writer = Trajectory.create(path)
    writer.write("notice", text="new")
    writer.close()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [item["text"] for item in lines_of(path)] == ["new"]  # Replaced, not appended.


def test_secrets_are_hidden_in_keys_values_and_cut_texts(tmp_path):
    path = tmp_path / "steps.jsonl"
    writer = Trajectory.create(path, [SECRET])
    writer.write("tool", arguments={SECRET: 1}, result=f"a {SECRET} b")
    # The cut falls inside the secret: only its start is left, and that must be hidden too.
    writer.write("message", text="x" * 19_996 + SECRET[:10])
    writer.close()
    content = path.read_text(encoding="utf-8")
    assert SECRET[:4] not in content and SECRET not in content
    assert "[secret]" in content


def test_secrets_split_across_text_are_hidden_when_joined(tmp_path):
    # Secrets are checked on whole texts, so a secret that a stream split is written joined.
    path = tmp_path / "steps.jsonl"
    writer = Trajectory.create(path, [SECRET])
    writer.write("message", text="first " + SECRET[:8] + SECRET[8:] + " last")
    writer.close()
    assert SECRET not in path.read_text(encoding="utf-8")


def test_the_size_limit_stops_the_file(tmp_path):
    path = tmp_path / "steps.jsonl"
    writer = Trajectory.create(path, limit=600)
    for number in range(20):
        writer.write("notice", text=f"step {number}")
    writer.close()
    assert path.stat().st_size <= 600 + 200
    assert lines_of(path)[-1]["type"] == "limit"


def test_the_reader_reports_damage_and_cleans_text(tmp_path, monkeypatch):
    monkeypatch.setattr(trajectory_module, "MAX_LINE_BYTES", 200)
    path = tmp_path / "steps.jsonl"
    long_line = b'{"type": "notice", "text": "' + b"y" * 300 + b'"}\n'
    path.write_bytes(
        b'{"type": "notice", "text": "ok"}\n'
        b"not json{\n"
        b"[1, 2]\n"
        b'{"no": "type"}\n'
        b'{"type": "message", "text": "a\\u001b[31mred"}\n'
        b'{"type": "notice", "text": "\xff bad utf-8"}\n' + long_line + b'{"type": "tests"}\n'
        b"raw\x1b control\n"
    )
    items = list(read_steps(path))
    steps = [item for item in items if isinstance(item, trajectory_module.Step)]
    damage = [item for item in items if isinstance(item, trajectory_module.Damage)]
    assert [item.number for item in steps] == [1, 2, 3, 4]
    assert [item.line for item in steps] == [1, 5, 6, 8]
    assert steps[1].record["text"] == "a\x1b[31mred"  # Escaped in the file, read back whole.
    assert [item.line for item in damage] == [2, 3, 4, 7, 9]
    reasons = [item.reason for item in damage]
    assert reasons == ["not_json", "not_step", "not_step", "too_long", "not_json"]


def test_inspect_shows_steps_and_refuses_what_it_cannot_read(tmp_path):
    path = tmp_path / "steps.jsonl"
    writer = Trajectory.create(path, [SECRET])
    writer.write("task", text="fix the sign")
    writer.write("tool", name="read_file", arguments={"path": "m.py"}, result="1: def")
    writer.write("outcome", status="applied", failure=None)
    writer.close()
    with path.open("a", encoding="utf-8") as handle:
        handle.write("damaged {\n")
    runner = CliRunner()
    listing = runner.invoke(app, ["inspect", str(path)])
    assert listing.exit_code == 0, listing.output
    assert "fix the sign" in listing.output and "read_file" in listing.output
    assert "Line 4 is damaged" in listing.output
    one = runner.invoke(app, ["inspect", str(path), "--step", "2"])
    assert one.exit_code == 0 and "Step 2" in one.output and "m.py" in one.output
    missing = runner.invoke(app, ["inspect", str(path), "--step", "9"])
    assert missing.exit_code != 0 and "No step 9" in missing.output
    json_lines = runner.invoke(app, ["inspect", str(path), "--json"])
    decoded = [json.loads(line) for line in json_lines.output.splitlines()]
    assert decoded[0]["step"] == 1 and decoded[-1] == {"damaged": 4, "reason": "not_json"}
    folder = runner.invoke(app, ["inspect", str(tmp_path)])
    assert folder.exit_code != 0


def test_inspect_cleans_control_characters_from_the_file(tmp_path):
    path = tmp_path / "steps.jsonl"
    path.write_text('{"type": "message", "text": "hi\\u001b]0;x\\u0007there"}\n', encoding="utf-8")
    result = CliRunner().invoke(app, ["inspect", str(path)])
    assert "\x1b" not in result.output and "\x07" not in result.output


def test_run_refuses_a_link_for_its_trajectory_before_it_starts(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    link = tmp_path / "steps.jsonl"
    link.symlink_to(victim)
    result = CliRunner().invoke(app, ["run", "fix it", "--trajectory", str(link)])
    shown = re.sub(r"[│\s]+", " ", result.output)  # The error box wraps the message.
    assert result.exit_code == 2 and "is a symbolic link" in shown
    assert victim.read_text(encoding="utf-8") == "keep"


async def test_an_unattended_task_writes_its_steps_to_the_file(signs, tmp_path):
    gateway = ScriptedGateway(FIX, "Done.")
    executor = AutonomousExecutor(root_path=signs, gateway=gateway, model_name=MODEL)
    executor.live = False
    executor.trajectory_file = tmp_path / "run.jsonl"
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    records = lines_of(tmp_path / "run.jsonl")
    kinds = [item["type"] for item in records]
    assert kinds[0] == "task" and kinds[-1] == "outcome"
    assert "request" in kinds and "tool" in kinds
    tool = next(item for item in records if item["type"] == "tool")
    assert (tool["name"], tool["failed"]) == ("edit_file", False)
    usage = next(item for item in records if item["type"] == "request")
    assert (usage["model"], usage["prompt_tokens"], usage["completion_tokens"]) == (MODEL, 10, 5)
    assert records[-1]["status"] == "applied" and records[-1]["text"] == "Done."
    assert type(executor.view).__name__ != "RecordingEvents"  # Put back after the task.


async def test_the_setting_applies_to_unattended_tasks_only(signs, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    executor = AutonomousExecutor(root_path=signs, gateway=ScriptedGateway(FIX, "Done."))
    executor.live, executor.trajectories, executor.task_id = False, True, "abc123"
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Safe") is False
    assert not (home / "trajectories").exists()  # Safe mode is not unattended.
    executor = AutonomousExecutor(root_path=signs, gateway=ScriptedGateway(FIX, "Done."))
    executor.live, executor.trajectories, executor.task_id = False, True, "abc123"
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    folder = home / "trajectories"
    assert [item.name for item in folder.iterdir()] == ["abc123.jsonl"]
    if os.name != "nt":
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / "abc123.jsonl").stat().st_mode) == 0o600


def test_a_project_file_cannot_switch_trajectories_on(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text("unattended:\n  trajectories: true\n", encoding="utf-8")
    assert ConfigManager(workspace_path=project).load_config().unattended.trajectories is False


async def test_an_interrupted_task_closes_its_file_and_says_so(signs, tmp_path):
    import asyncio

    class Interrupted(ScriptedGateway):
        async def execute_request(self, request):
            raise asyncio.CancelledError()

    executor = AutonomousExecutor(root_path=signs, gateway=Interrupted([]), model_name=MODEL)
    executor.live = False
    executor.trajectory_file = tmp_path / "cut.jsonl"
    with pytest.raises(asyncio.CancelledError):
        await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    records = lines_of(tmp_path / "cut.jsonl")
    assert records[-1]["type"] == "outcome"
    assert (records[-1]["status"], records[-1]["failure"]) == ("failed", "interrupted")
    assert records[-1]["error"] == "Interrupted"
    assert type(executor.view).__name__ != "RecordingEvents"  # Restored for the next task.
    assert executor._trajectory is None


def test_pruning_keeps_the_newest_files_within_both_limits(tmp_path):
    folder = tmp_path / "trajectories"
    folder.mkdir()
    for number in range(55):
        path = folder / f"task{number:02d}.jsonl"
        path.write_bytes(b"x" * 10)
        os.utime(path, (1_000 + number, 1_000 + number))  # Later numbers are newer.
    (folder / "notes.txt").write_text("keep me", encoding="utf-8")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("keep me too", encoding="utf-8")
    (folder / "linked.jsonl").symlink_to(outside)
    trajectory_module.prune_folder(folder, reserve=0)
    names = sorted(item.name for item in folder.iterdir())
    kept = [name for name in names if name.startswith("task")]
    assert len(kept) == 49 and "task54.jsonl" in kept and "task05.jsonl" not in kept
    assert "notes.txt" in names and "linked.jsonl" in names
    assert outside.read_text(encoding="utf-8") == "keep me too"
    # Within the byte limit, the newest files stay and the rest go.
    trajectory_module.prune_folder(folder, reserve=0, keep_files=50, keep_bytes=45)
    assert sorted(p.name for p in folder.glob("task*")) == [
        "task51.jsonl",
        "task52.jsonl",
        "task53.jsonl",
        "task54.jsonl",
    ]


async def test_a_default_folder_is_pruned_before_a_new_file(signs, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    folder = home / "trajectories"
    folder.mkdir(parents=True)
    for number in range(52):
        (folder / f"old{number:02d}.jsonl").write_text("{}\n", encoding="utf-8")
        os.utime(folder / f"old{number:02d}.jsonl", (1_000 + number, 1_000 + number))
    executor = AutonomousExecutor(root_path=signs, gateway=ScriptedGateway(FIX, "Done."))
    executor.live, executor.trajectories, executor.task_id = False, True, "fresh1"
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    files = sorted(item.name for item in folder.iterdir())
    assert len(files) == 50 and "fresh1.jsonl" in files and "old00.jsonl" not in files
