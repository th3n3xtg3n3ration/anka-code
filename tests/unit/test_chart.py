# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Charts from data in an answer: drawn as text bars, from plain JSON only, never run."""

import io
import json

from rich.console import Console

from anka.agent.prompts import CHART_HOW, chart_note
from anka.cli.ui import chart
from anka.cli.ui.style import AnswerMarkdown

SALES = '{"title": "Sales", "labels": ["Jan", "Feb"], "values": [2, 4]}'


def test_bars_are_drawn_in_proportion_under_a_title():
    lines = chart.draw(SALES).split("\n")
    assert lines[0] == "Sales"
    jan, feb = lines[1].count(chart.BLOCK), lines[2].count(chart.BLOCK)
    assert feb == chart.BAR_MAX and jan == chart.BAR_MAX // 2
    assert lines[2].endswith(" 4") and lines[1].endswith(" 2")


def test_a_small_value_still_shows_as_one_bar():
    lines = chart.draw('{"labels": ["a", "b"], "values": [1, 1000]}').split("\n")
    assert lines[0].count(chart.BLOCK) == 1


def test_a_text_that_is_not_json_is_not_drawn():
    assert chart.draw("labels: Jan, Feb") is None


def test_negative_missing_and_mismatched_values_are_not_drawn():
    assert chart.draw('{"labels": ["a"], "values": [-1]}') is None
    assert chart.draw('{"labels": ["a", "b"], "values": [1]}') is None
    assert chart.draw('{"labels": ["a"]}') is None


def test_booleans_and_not_a_number_are_not_drawn():
    assert chart.draw('{"labels": ["a"], "values": [true]}') is None
    assert chart.draw('{"labels": ["a"], "values": [NaN]}') is None


def test_more_than_the_bar_limit_is_not_drawn():
    labels = [f"l{index}" for index in range(chart.MAX_BARS + 1)]
    values = list(range(1, chart.MAX_BARS + 2))
    assert chart.draw(json.dumps({"labels": labels, "values": values})) is None
    assert chart.draw(json.dumps({"labels": labels[:-1], "values": values[:-1]})) is not None


def test_control_characters_and_markup_in_labels_are_shown_as_text():
    source = '{"labels": ["\\u001b[31mred", "[bold]x[/bold]"], "values": [1, 2]}'
    drawn = chart.draw(source)
    assert "\x1b" not in drawn and "[bold]x[/bold]" in drawn


def test_a_long_label_is_cut():
    label = "x" * 80
    drawn = chart.draw(json.dumps({"labels": [label], "values": [1]}))
    assert "…" in drawn and len(drawn.split(" ")[0]) <= chart.MAX_LABEL


def _rendered(markdown: str) -> str:
    out = io.StringIO()
    Console(file=out, width=80, color_system=None).print(AnswerMarkdown(markdown))
    return out.getvalue()


def test_a_chart_block_in_an_answer_is_drawn_not_printed_as_json():
    text = _rendered(f"Here is the trend:\n\n```chart\n{SALES}\n```\n")
    assert chart.BLOCK in text and '"labels"' not in text


def test_a_chart_block_that_does_not_fit_stays_as_text():
    text = _rendered('```chart\n{"labels": ["a"], "values": [-3]}\n```\n')
    assert '"values"' in text


def test_the_chart_note_is_sent_only_with_a_request_for_a_chart():
    assert chart_note("draw a bar chart of the sales") == CHART_HOW
    assert chart_note("grafiğini çiz") == CHART_HOW
    assert chart_note("fix the total function") == ""
