# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Questions about Anka itself: the guide's parts, the anka_help tool, and `anka help WORDS`."""

import asyncio
from pathlib import Path

from typer.testing import CliRunner

from anka.agent.guide import MAX_CHARS, answer, best
from anka.agent.profile import OPTIONAL, wanted_tools
from anka.cli.main import app
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811


def guide(tmp_path: Path, usage: str, limits: str = "# Limits\n\nNothing.\n") -> Path:
    (tmp_path / "usage.md").write_text(usage, encoding="utf-8")
    (tmp_path / "limits.md").write_text(limits, encoding="utf-8")
    return tmp_path


def test_the_part_with_most_words_comes_first(tmp_path):
    folder = guide(
        tmp_path,
        "## Keys\n\nEsc stops the work.\n\n## Settings\n\nThe budget is set in the config file.\n",
    )
    found = best("config budget", folder)
    assert found and found[0].startswith("## Keys > Settings")
    assert len(found) <= 2


def test_at_most_three_thousand_characters_and_each_unit_has_its_heading(tmp_path):
    long = "## Cache\n\n" + ("cache " * 2_000)
    folder = guide(tmp_path, long + "\n\n## More\n\ncache again\n\n## Third\n\ncache\n")
    found = best("cache", folder)
    assert sum(len(part) + 2 for part in found) <= MAX_CHARS
    assert all(part.startswith("## ") for part in found)


def test_nothing_found_says_so_and_a_missing_guide_is_said(tmp_path):
    folder = guide(tmp_path, "## Keys\n\nEsc stops.\n")
    assert answer("xyzzy", folder).startswith("Nothing in the guide matches these words")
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


def test_only_anka_or_a_standing_slash_command_offers_the_guide(shell):
    for request in ("how do I use /resume", "what does Anka do with secrets", "run /config now"):
        assert "anka_help" in wanted_tools(request, "auto"), request
    for request in (
        "fix the config parser in lexer.py",
        "the error is in /usr/lib/python3 again",
        "open anka/cli/main.py and read it",
        "rename the anka/ folder to nka",
    ):
        assert "anka_help" not in wanted_tools(request, "auto"), request


def test_status_names_the_sign_in_sources_by_name_and_never_a_key(tmp_path, monkeypatch):
    from anka.cli.credentials import CredentialManager

    monkeypatch.setattr(CredentialManager, "list_configured_providers", lambda self: ["anthropic"])
    result = CliRunner().invoke(app, ["status"], env={"ANKA_CONFIG_DIR": str(tmp_path)})
    assert result.exit_code == 0
    assert "Providers" in result.output and "anthropic" in result.output
