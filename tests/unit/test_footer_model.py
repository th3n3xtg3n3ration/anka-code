# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A long model name in the footer is cut with "…", and the footer never runs past the width."""

from io import StringIO

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.cells import cell_len
from rich.console import Console

from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen

LONG = "hezarfen-qwen3-4b-16k:latest"
VERY_LONG = "provider/" + "model-with-a-very-long-name-" * 3 + "latest"


def footer(tmp_path, columns, model=LONG):
    with create_pipe_input() as pipe:
        screen = Screen(
            ComposerState("w", "main", model, 5.0),
            tmp_path,
            Console(file=StringIO(), width=columns, color_system=None),
            arguments={},
            prompt_input=pipe,
            prompt_output=DummyOutput(),
        )
        screen._columns = lambda: columns
        return "".join(text for _style, text in screen._status_line())


def test_a_very_long_model_name_is_cut_with_an_ellipsis_at_60_columns(tmp_path):
    line = footer(tmp_path, 60, model=VERY_LONG)
    assert "…" in line
    assert VERY_LONG.split("/")[-1] not in line
    assert cell_len(line) <= 60


def test_a_name_that_fits_is_not_cut_at_60_columns(tmp_path):
    line = footer(tmp_path, 60)
    assert LONG in line and "…" not in line


def test_a_short_model_name_is_shown_whole(tmp_path):
    assert "qwen" in footer(tmp_path, 120, model="x/qwen-small") and "…" not in footer(
        tmp_path, 120, model="x/qwen-small"
    )


def test_the_footer_fits_the_width_at_80_columns(tmp_path):
    assert cell_len(footer(tmp_path, 80)) <= 80
