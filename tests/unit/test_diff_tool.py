# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/diff tool: one plain name, passed as an argument; never a shell, never a project's choice."""

import pytest

from anka.cli import diff_tool
from anka.cli.config.manager import PERSONAL_SETTINGS, AnkaCLIConfig


@pytest.mark.parametrize("name", ["meld", "vimdiff", "code-diff", "my_tool.2"])
def test_a_plain_name_is_accepted(name):
    assert diff_tool.valid(name)
    assert diff_tool.command(name, "HEAD")[:4] == [
        "git",
        "difftool",
        "--no-prompt",
        f"--tool={name}",
    ]


@pytest.mark.parametrize(
    "name", ["", "meld; rm -rf ~", "a b", "--help", "$(id)", "x" * 41, "../tool"]
)
def test_a_name_that_is_not_one_word_is_refused(name):
    assert not diff_tool.valid(name)
    with pytest.raises(ValueError):
        diff_tool.command(name, "HEAD")


def test_the_command_is_a_list_with_no_shell():
    args = diff_tool.command("meld", "HEAD")
    assert isinstance(args, list) and all(isinstance(item, str) for item in args)


def test_the_tool_is_none_by_default():
    assert AnkaCLIConfig().diff_tool == ""


def test_a_project_file_cannot_name_the_tool():
    assert "diff_tool" in PERSONAL_SETTINGS
