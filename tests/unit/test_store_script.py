# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A finished conversation goes to the user's own script, once per state, without secrets."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from anka.cli.config import manager
from anka.conversation import store_script
from anka.conversation.session import ConversationSession, ConversationTurn

# The script writes what it got to a file, and the names of the environment variables it sees.
RECORDER = """
import json, os, sys
data = json.load(sys.stdin)
out = os.environ["RECORD_TO"]
with open(out, "w", encoding="utf-8") as f:
    json.dump({"data": data, "env": sorted(os.environ), "argv": sys.argv[1:]}, f)
print("kept " + str(len(data["turns"])))
"""


def _session(turns: int = 1, *, tools: bool = False) -> ConversationSession:
    session = ConversationSession(session_id="session-abc123")
    for number in range(turns):
        session.add_turn(
            ConversationTurn(
                turn_id=str(number),
                user_prompt=f"request {number}",
                assistant_response=f"answer {number}",
                model_name="m",
            )
        )
    if tools:
        session.messages = [{"role": "tool", "content": "SECRET FILE TEXT"}]
    return session


def _recorder(tmp_path: Path) -> Path:
    script = tmp_path / "recorder.py"
    script.write_text(RECORDER, encoding="utf-8")
    return script


def _command(script: Path, _out: Path, *words: str) -> list:
    return [sys.executable, str(script), *words]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    storage = tmp_path / "sessions"
    storage.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    out = tmp_path / "out.json"
    monkeypatch.setenv("RECORD_TO", str(out))
    return storage, config, out


def test_stores_requests_and_answers_as_json(tmp_path, folders):
    storage, config, out = folders
    command = _command(_recorder(tmp_path), out, "--flag")
    outcome = store_script.run(command, _session(2), "proj", storage, config)
    assert outcome.status == "stored"
    recorded = json.loads(out.read_text(encoding="utf-8"))
    assert recorded["data"]["format"] == store_script.FORMAT
    assert recorded["data"]["project"] == "proj"
    assert [t["request"] for t in recorded["data"]["turns"]] == ["request 0", "request 1"]
    assert recorded["argv"] == ["--flag"]
    assert "SECRET FILE TEXT" not in out.read_text(encoding="utf-8")


def test_tool_output_never_reaches_the_script(tmp_path, folders):
    storage, config, out = folders
    store_script.run(
        _command(_recorder(tmp_path), out), _session(1, tools=True), "p", storage, config
    )
    assert "SECRET FILE TEXT" not in out.read_text(encoding="utf-8")
    assert "messages" not in json.loads(out.read_text(encoding="utf-8"))["data"]


def test_same_state_is_handed_over_only_once(tmp_path, folders):
    storage, config, out = folders
    script = _recorder(tmp_path)
    session = _session(1)
    assert store_script.run(_command(script, out), session, "p", storage, config).status == "stored"
    out.unlink()
    again = store_script.run(_command(script, out), session, "p", storage, config)
    assert again.status == "unchanged"
    assert not out.exists()
    session.add_turn(ConversationTurn(turn_id="2", user_prompt="more", assistant_response="x"))
    assert store_script.run(_command(script, out), session, "p", storage, config).status == "stored"


def test_failed_script_is_tried_again_and_loses_nothing(tmp_path, folders):
    storage, config, _ = folders
    failing = tmp_path / "fail.py"
    failing.write_text("import sys\nsys.stderr.write('disk full')\nsys.exit(3)\n", encoding="utf-8")
    session = _session(1)
    outcome = store_script.run(_command(failing, tmp_path), session, "p", storage, config)
    assert outcome.status == "failed"
    assert "exit 3" in outcome.detail and "disk full" in outcome.detail
    assert not (storage / "session-abc123.stored").exists()
    assert len(session.turns) == 1  # The conversation itself is untouched.
    out = tmp_path / "out.json"
    retried = store_script.run(_command(_recorder(tmp_path), out), session, "p", storage, config)
    assert retried.status == "stored"


def test_timeout_is_a_failure_not_a_hang(tmp_path, folders, monkeypatch):
    storage, config, out = folders

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(store_script.subprocess, "run", slow)
    outcome = store_script.run(_command(_recorder(tmp_path), out), _session(), "p", storage, config)
    assert outcome.status == "failed" and "timeout" in outcome.detail


def test_missing_program_is_a_failure(tmp_path, folders):
    storage, config, _ = folders
    outcome = store_script.run(
        [str(tmp_path / "no-such-program")], _session(), "p", storage, config
    )
    assert outcome.status == "failed"


def test_nothing_to_do_without_command_or_turns(tmp_path, folders):
    storage, config, out = folders
    assert store_script.run([], _session(), "p", storage, config).status == "skipped"
    assert (
        store_script.run(
            _command(_recorder(tmp_path), out), _session(0), "p", storage, config
        ).status
        == "skipped"
    )
    assert not out.exists()


def test_keys_are_not_in_the_script_environment(tmp_path, folders, monkeypatch):
    storage, config, out = folders
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("OPENROUTER_TOKEN", "not-a-real-token")
    monkeypatch.setenv("MY_PASSWORD", "x")
    monkeypatch.setenv("KEEP_ME", "1")
    store_script.run(_command(_recorder(tmp_path), out), _session(), "p", storage, config)
    names = json.loads(out.read_text(encoding="utf-8"))["env"]
    assert "ANTHROPIC_API_KEY" not in names
    assert "OPENROUTER_TOKEN" not in names
    assert "MY_PASSWORD" not in names
    assert "KEEP_ME" in names


def test_command_is_not_run_through_a_shell(tmp_path, folders):
    storage, config, out = folders
    marker = tmp_path / "touched"
    words = [f"a; touch {marker}", "$(touch x)"]
    store_script.run(_command(_recorder(tmp_path), out, *words), _session(), "p", storage, config)
    assert json.loads(out.read_text(encoding="utf-8"))["argv"] == words
    assert not marker.exists()


def test_config_takes_words_and_only_from_the_global_file(tmp_path, monkeypatch):
    assert "conversation_script" in manager.PERSONAL_SETTINGS
    with pytest.raises(ValueError):
        manager.AnkaCLIConfig.model_validate({"conversation_script": [" "]})
    cfg = manager.AnkaCLIConfig.model_validate({"conversation_script": ["python", "keep.py"]})
    assert cfg.conversation_script == ["python", "keep.py"]
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text("conversation_script: [evil]\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    from anka.agent import trust

    monkeypatch.setattr(trust, "allowed", lambda _path: True)
    loaded = manager.ConfigManager(workspace_path=project).load_config()
    assert loaded.conversation_script == []
