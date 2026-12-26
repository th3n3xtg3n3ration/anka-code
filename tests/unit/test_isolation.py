# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Escape tests for the generated-code sandbox."""

import os
import socket
import sys
import threading
import time

import pytest

from anka.execution.isolation import isolation_available, run_isolated
from anka.execution.process import WINDOWS

pytestmark = pytest.mark.skipif(
    not isolation_available(), reason="no sandbox mechanism on this system"
)


@pytest.fixture
def scratch(tmp_path):
    path = tmp_path / "scratch"
    path.mkdir()
    return path


def run(scratch, code, timeout=20.0, **kwargs):
    return run_isolated([sys.executable, "-c", code], scratch, scratch, timeout, **kwargs)


def test_can_write_only_inside_scratch(scratch, tmp_path):
    outside = tmp_path / "outside.txt"
    assert run(scratch, "open('inside.txt', 'w').write('x')").returncode == 0
    assert run(scratch, f"open({str(outside)!r}, 'w').write('x')").returncode != 0
    assert (scratch / "inside.txt").exists()
    assert not outside.exists()


def test_provider_keys_are_not_inherited(scratch, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    result = run(scratch, "import os; print(dict(os.environ))")
    assert result.returncode == 0
    assert "must-not-leak" not in result.output


def test_credential_directory_is_unreadable(scratch, tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    (config / "credentials.json").write_text("top-secret", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    result = run(scratch, f"print(open({str(config / 'credentials.json')!r}).read())")
    assert result.returncode != 0
    assert "top-secret" not in result.output


def test_network_is_blocked(scratch):
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        result = run(scratch, f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)")
    assert result.returncode != 0


@pytest.mark.skipif(WINDOWS, reason="test_winbox.py asks this for Windows")
def test_cannot_signal_other_processes(scratch):
    assert run(scratch, f"import os; os.kill({os.getpid()}, 0)").returncode != 0


def test_timeout_and_cancellation_stop_the_command(scratch):
    result = run(scratch, "import time; time.sleep(30)", timeout=1.0)
    assert result.timed_out
    assert result.duration_seconds < 10

    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        run(scratch, "import time; time.sleep(30)", cancelled=cancelled)


def test_detached_children_do_not_survive(scratch):
    code = (
        "import subprocess, sys\n"
        'child = \'import time\\nwhile True: open("beat", "w").write(str(time.time())); '
        "time.sleep(0.05)'\n"
        "subprocess.Popen([sys.executable, '-c', child], start_new_session=True)\n"
        "import time; time.sleep(1)\n"
    )
    assert run(scratch, code).returncode == 0
    before = (scratch / "beat").read_text() if (scratch / "beat").exists() else ""
    time.sleep(0.5)
    after = (scratch / "beat").read_text() if (scratch / "beat").exists() else ""
    assert before == after
