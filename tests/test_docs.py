# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The docs say what the code does: these fail when one of them falls behind."""

import re
from pathlib import Path

import pytest
import typer.main

import anka
from anka.cli.commands import COMMANDS
from anka.cli.main import app
from tools.check import tests_for as chosen_tests

ROOT = Path(__file__).resolve().parent.parent
DOCS = [*sorted(ROOT.glob("*.md")), *sorted((ROOT / "docs").glob("*.md"))]
LINK = re.compile(r"\]\(([^)\s]+)\)")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_every_link_leads_somewhere(path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    missing = [
        target
        for target in LINK.findall(text)
        if not re.match(r"[a-z]+:|#", target)
        and not (path.parent / target.partition("#")[0]).exists()
    ]
    assert not missing


def headings(text):
    """The anchors that GitHub gives the headings of a Markdown text."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    found, seen = set(), {}
    for title in re.findall(r"^#{1,6} (.+)$", text, flags=re.M):
        slug = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        found.add(slug if count == 0 else f"{slug}-{count}")
        seen[slug] = count + 1
    return found


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_every_anchor_leads_to_a_heading(path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    missing = []
    for target in LINK.findall(text):
        name, _, anchor = target.partition("#")
        if re.match(r"[a-z]+:", target) or not anchor:
            continue
        other = path.parent / name if name else path
        if other.suffix == ".md" and other.is_file():
            if anchor not in headings(other.read_text(encoding="utf-8")):
                missing.append(target)
    assert not missing


def test_every_command_is_in_the_guide():
    guide = read("docs/usage.md")
    names = {command.name for command in app.registered_commands if not command.hidden}
    names |= {group.name for group in app.registered_groups}
    assert not [name for name in sorted(names) if not re.search(rf"\banka {name}\b", guide)]


def test_every_subcommand_is_in_the_guide():
    guide = read("docs/usage.md")
    root = typer.main.get_command(app)
    names = [
        f"{group} {name}"
        for group, command in root.commands.items()
        if hasattr(command, "commands")
        for name, sub in command.commands.items()
        if not sub.hidden
    ]
    assert not [name for name in sorted(names) if not re.search(rf"\banka {name}\b", guide)]


def test_every_slash_command_is_in_the_guide():
    guide = read("docs/usage.md")
    assert not [name for name in COMMANDS if not re.search(rf"{re.escape(name)}\b", guide)]


def test_the_version_is_the_same_everywhere():
    version = anka.__version__
    assert f"Version {version.rpartition('.')[0]}." in read("docs/limits.md")
    assert f'"version": "{version}"' in read("editors/vscode/package.json")
    assert re.search(r"^## (\d+\.\d+\.\d+) ", read("CHANGELOG.md"), re.M)[1] == version
    assert f"anka-code@v{version}" in read("docs/usage.md")


def test_every_step_of_the_roadmap_says_when_it_is_done():
    road = read("ROADMAP.md").partition("## The road to 1.0")[2].partition("\n## ")[0]
    steps = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in road.splitlines()
        if re.search(r"\*\*\d+\. ", line)
    ]
    numbers = [int(match[1]) for step in steps if (match := re.match(r"\*\*(\d+)\.", step[1]))]
    assert numbers == list(range(1, len(numbers) + 1)) and numbers
    assert all(len(step) == 4 and step[3] for step in steps)


def test_the_short_check_picks_the_tests_that_import_a_changed_module(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("from anka.cli import worktree\n")
    (tmp_path / "tests" / "test_b.py").write_text("from anka.agent.mcp import (\n    McpHub,\n)\n")
    (tmp_path / "tests" / "test_c.py").write_text("import json\n")
    assert chosen_tests(["anka/cli/worktree.py"], tmp_path) == ["tests/test_a.py"]
    assert chosen_tests(["anka/agent/mcp.py", "README.md"], tmp_path) == ["tests/test_b.py"]
    assert chosen_tests(["tests/test_c.py", "tests/gone/test_x.py"], tmp_path) == [
        "tests/test_c.py"
    ]
