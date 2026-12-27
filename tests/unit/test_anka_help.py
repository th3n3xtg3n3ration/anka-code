# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Questions about Anka itself: the guide's parts, the anka_help tool, and `anka help WORDS`."""

import asyncio
from pathlib import Path

from typer.testing import CliRunner

from anka.agent.guide import MAX_CHARS, answer, best, parts
from anka.agent.profile import OPTIONAL, wanted_tools
from anka.cli.main import app
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811


def guide(tmp_path: Path, usage: str, limits: str = "# Limits\n\nNothing.\n") -> Path:
    (tmp_path / "usage.md").write_text(usage, encoding="utf-8")
    (tmp_path / "limits.md").write_text(limits, encoding="utf-8")
    return tmp_path


def test_parts_keep_their_headings_and_drop_nothing():
    text = "intro line\n\n## Keys\n\nEsc stops.\n\n## Settings\n\nThe file is config.toml.\n"
    found = parts(text)
    assert found[0] == "intro line"
    assert found[1].startswith("## Keys") and found[2].startswith("## Settings")


def test_the_part_with_most_words_comes_first(tmp_path):
    folder = guide(
        tmp_path,
        "## Keys\n\nEsc stops the work.\n\n## Settings\n\nThe budget is set in the config file.\n",
    )
    found = best("config budget", folder)
    assert found and found[0].startswith("## Settings")
    assert len(found) <= 2


def test_at_most_two_parts_and_three_thousand_characters(tmp_path):
    long = "## Cache\n\n" + ("cache " * 2_000)
    folder = guide(tmp_path, long + "\n\n## More\n\ncache again\n\n## Third\n\ncache\n")
    text = answer("cache", folder)
    assert text.count("## ") <= 2
    assert len(text) <= MAX_CHARS + 200  # The header line is added to the two parts.


def test_nothing_found_says_so_and_a_missing_guide_is_said(tmp_path):
    folder = guide(tmp_path, "## Keys\n\nEsc stops.\n")
    assert answer("xyzzy", folder) == "The guide has nothing about these words: xyzzy"
    assert "not in this copy" in answer("keys", tmp_path / "missing")
    assert "Say in words" in answer("   ", folder)


def test_the_shipped_guide_answers_a_question_about_resuming():
    text = answer("resume conversation")
    assert "/resume" in text


def test_only_questions_about_anka_offer_the_tool_to_a_small_model():
    assert "anka_help" in OPTIONAL
    assert "anka_help" in wanted_tools("how do I use /resume", "auto")
    assert "anka_help" in wanted_tools("what does Anka do with secrets", "ask")
    assert "anka_help" not in wanted_tools("fix the parser in lexer.py", "auto")


def test_the_tool_returns_the_guide_as_text_and_changes_nothing(shell):
    outcome = asyncio.run(shell.agent.toolbox._anka_help({"words": "limits"}, None))
    assert outcome.content and not outcome.failed


def test_a_small_model_is_not_sent_the_tool_unless_the_request_is_about_anka(shell):
    toolbox = shell.agent.toolbox
    toolbox.request_profile = ("fix the parser in lexer.py", "auto")
    assert "anka_help" not in {spec["name"] for spec in toolbox.specs}
    toolbox.request_profile = ("how does /resume work in Anka", "auto")
    assert "anka_help" in {spec["name"] for spec in toolbox.specs}


def test_anka_help_in_the_terminal_needs_no_model(tmp_path):
    result = CliRunner().invoke(app, ["help", "resume"], env={"ANKA_CONFIG_DIR": str(tmp_path)})
    assert result.exit_code == 0
    assert "/resume" in result.output


def test_an_installed_copy_reads_the_guide_beside_the_package(tmp_path):
    # A built package holds anka/guide; the repository's docs folder is only the fallback.
    import importlib.util

    import anka.agent.guide as guide_module

    tree = tmp_path / "anka"
    (tree / "agent").mkdir(parents=True)
    (tree / "guide").mkdir()
    source = Path(guide_module.__file__)
    copied = tree / "agent" / "guide.py"
    copied.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    (tree / "guide" / "usage.md").write_text("# Usage\n", encoding="utf-8")
    (tree / "guide" / "limits.md").write_text("# Limits\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("installed_guide", copied)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.guide_folder() == tree / "guide"
    assert guide_module.guide_folder() == Path(guide_module.__file__).resolve().parents[2] / "docs"
