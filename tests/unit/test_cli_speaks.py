# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every text a command prints for people goes through t(); machine output stays English."""

import ast
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

import anka
from anka.cli import language
from anka.cli.main import app

PRINTERS = {"print", "echo", "secho", "BadParameter", "prompt", "confirm", "Abort"}
TRANSLATORS = {"t", "counted"}
MARKUP = re.compile(r"\[/?[^\]]*\]")
WORD = re.compile(r"[^\W\d_]{3,}")
STYLES = {
    "bold",
    "dim",
    "italic",
    "underline",
    "red",
    "green",
    "yellow",
    "cyan",
    "blue",
    "white",
    "magenta",
}

# Texts that stay English, with the reason: (file, start of the text).
ALLOWED = [
    ("main.py", "Anka Code"),  # --version: a script reads it.
    ("shell.py", "bold"),  # Rich style names, not text.
    ("trajectory_view.py", "damaged reason"),  # JSON for programs.
]


def _literal_text(node):
    """The literal parts of a printed argument, joined, leaving out what t() returns."""
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") in TRANSLATORS:
        return ""
    if isinstance(node, ast.Subscript):  # A value from data, such as entry["path"].
        return ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        words = node.value.split()
        return "" if words and all(word in STYLES for word in words) else node.value
    return " ".join(_literal_text(child) for child in ast.iter_child_nodes(node))


def unshown_texts():
    """(file, line, text) of each printed English text that is not translated."""
    package = Path(anka.__file__).parent / "cli"
    found = []
    for path in sorted(package.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in PRINTERS or not node.args:
                continue
            text = _literal_text(node.args[0])
            plain = MARKUP.sub("", text).strip()
            kept = any(path.name == name and plain.startswith(start) for name, start in ALLOWED)
            if WORD.search(plain) and not kept:
                found.append((path.name, node.lineno, text[:60]))
    return found


def test_printed_texts_are_translated():
    assert unshown_texts() == []


def test_the_scan_sees_untranslated_text(tmp_path, monkeypatch):
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli" / "sample.py").write_text(
        'console.print(f"[dim]Queued {n} tasks[/dim]")\nconsole.print(t("Queued {n} tasks"))\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(anka, "__file__", str(tmp_path / "__init__.py"))
    found = unshown_texts()
    assert [(name, line) for name, line, _text in found] == [("sample.py", 1)]


def test_the_fact_labels_are_translated():
    keys = set()
    tree = ast.parse((Path(anka.__file__).parent / "cli" / "main.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_facts":
            keys |= {k.value for k in node.args[0].keys if isinstance(k, ast.Constant)}
    assert keys - set(language.TURKISH) == set()


def test_the_table_headers_are_translated():
    headers = ("Task", "Status", "Tests", "Cost", "Description", "Model", "Solved", "Tries")
    headers += ("Time", "Tokens", "Error:", "FAIL", "next: {time}", "Queued", "Undone:")
    assert [text for text in headers if text not in language.TURKISH] == []


@pytest.fixture
def turkish(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_LANG", "tr")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    yield tmp_path


def test_doctor_spec_and_queue_speak_turkish(turkish):
    runner = CliRunner()
    doctor = runner.invoke(app, ["doctor"])
    assert doctor.exit_code == 0, doctor.output
    assert "Çalışma klasörü" in doctor.output and "Workspace" not in doctor.output
    spec = runner.invoke(app, ["spec", "list", "--root", str(turkish)])
    assert "Henüz spec yok" in spec.output, spec.output
    queue = runner.invoke(app, ["queue", "list", "--root", str(turkish)])
    assert "Bu çalışma alanı için sıraya alınmış görev yok." in queue.output, queue.output


def test_status_and_errors_speak_turkish(turkish):
    runner = CliRunner()
    status = runner.invoke(app, ["status", "--root", str(turkish)])
    assert "Proje" in status.output and "Project" not in status.output, status.output
    missing = runner.invoke(app, ["queue", "show", "nope"])
    assert "Görev yok: nope" in missing.output, missing.output
    wrong = runner.invoke(app, ["--worktree", "x", "status"])
    assert "yalnızca konsolla" in wrong.output, wrong.output


def test_machine_output_stays_english(turkish):
    result = CliRunner().invoke(app, ["usage", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert set(data) >= {"from", "to", "total", "project", "days", "models"}
