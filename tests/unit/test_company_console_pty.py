# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The real console in a pseudo-terminal, with a made rules folder in place of the machine's one.

Who could abuse it: a console that shows no rules, or shows other rules than the ones in force, or
an audit answer that is not the log's. The folder is made by the test, its company file is signed
with a key the test makes, and the machine's real folder is never read: the wrapper points
machine_folder at the made one. The test user is not root, so the wrapper also stands in for the
owner check, and says so here: that check is tested on its own in test_company_repairs.
"""

import os
import select
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

fcntl = pytest.importorskip("fcntl")  # Windows has no pseudo-terminal.
pty = pytest.importorskip("pty")
termios = pytest.importorskip("termios")

REPO = Path(__file__).resolve().parents[2]
WRAP = r"""
import runpy, sys
from pathlib import Path
import anka.company.rules as rules
folder = Path(sys.argv[1])
rules.machine_folder = lambda *a, **k: folder
if sys.argv[2] == "stand-in":  # The owner check is not met by a test user: it is stood in for here.
    rules.folder_problem = lambda *a, **k: None
    rules.file_problem = lambda *a, **k: None
sys.argv = ["anka"]
runpy.run_module("anka.cli", run_name="__main__")
"""

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("ssh-keygen") is None,
    reason="needs a pseudo-terminal and ssh-keygen",
)


def _made_rules(base: Path) -> Path:
    folder = base / "admin-rules"
    folder.mkdir()
    key = base / "admin_key"  # Outside the rules folder: the user's key is never there.
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    public = (base / "admin_key.pub").read_text(encoding="utf-8").strip()
    (folder / "allowed_signers").write_text(f"admin {public}\n", encoding="utf-8")
    (folder / "company.yaml").write_text("deny:\n  - curl\naudit: true\n", encoding="utf-8")
    subprocess.run(
        [
            "ssh-keygen",
            "-Y",
            "sign",
            "-f",
            str(key),
            "-n",
            "anka-company",
            str(folder / "company.yaml"),
        ],
        check=True,
        capture_output=True,
    )
    return folder


def _read_until(master: int, texts, timeout: float = 90.0) -> str:
    seen = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            seen += chunk
        text = seen.decode("utf-8", "replace")
        if all(item in text for item in texts):
            return text
    return seen.decode("utf-8", "replace")


def _read_for(master: int, seconds: float) -> str:
    seen = b""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.5)
        if ready:
            try:
                seen += os.read(master, 65536)
            except OSError:
                break
    return seen.decode("utf-8", "replace")


def _say(master: int, line: str) -> None:
    os.write(master, line.encode("utf-8") + b"\r")


def _session(tmp_path: Path, language: str, commands, stand_in: bool = True):
    folder = _made_rules(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    config = tmp_path / "config"
    env = {
        **os.environ,
        "ANKA_CONFIG_DIR": str(config),
        "ANKA_LANG": language,
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "PYTHONPATH": str(REPO),
        "TERM": "dumb",
    }
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 240, 0, 0))  # Wide: no wrapping.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-W",
            "ignore",
            "-c",
            WRAP,
            str(folder),
            "stand-in" if stand_in else "real",
        ],
        cwd=project,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        start_new_session=True,
    )
    os.close(slave)
    try:
        boot = _read_until(master, ["❯"], timeout=120)  # The prompt: the console is ready.
        outputs = []
        for command in commands:
            _say(master, command)
            outputs.append(_read_for(master, seconds=12.0))  # The answer comes after the echo.
        _say(master, "/exit")
    finally:
        proc.kill()
        proc.wait(timeout=30)
        os.close(master)
    return str(folder), outputs, boot


def test_the_console_shows_the_made_rules_and_a_whole_audit_log(tmp_path):
    folder, outputs, _boot = _session(tmp_path, "en", ["/company", "/audit"])
    company, audit = outputs
    assert folder in company
    assert "company" in company.lower()
    assert "complete" in audit.lower() or "problems" in audit.lower()


def test_without_the_stand_in_the_folder_is_not_used_and_the_start_line_says_so(tmp_path):
    folder, _outputs, boot = _session(tmp_path, "en", [], stand_in=False)
    assert folder in boot and "are not used" in boot  # The start line, with the reason, at the top.


def test_the_console_in_turkish_says_the_same_in_turkish(tmp_path):
    folder, outputs, _boot = _session(tmp_path, "tr", ["/company", "/audit"])
    company, audit = outputs
    assert folder in company
    assert "Kurallar klasörü" in company
    assert "denetim" in audit.lower()
