# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Drawn diagrams and link targets in answers; what cannot be drawn stays source text."""

from io import StringIO

from rich.console import Console

from anka.cli.ui.diagram import draw
from anka.cli.ui.style import AnswerMarkdown, show_link_targets


def rendered(markdown: str) -> str:
    stream = StringIO()
    Console(file=stream, width=80, color_system=None, force_terminal=False).print(
        AnswerMarkdown(markdown)
    )
    return stream.getvalue()


def test_flowchart_shows_labels_and_branches():
    drawn = draw("flowchart TD\n A[Start] --> B{Check}\n B -->|yes| C[Done]\n B -- no --> D[Retry]")
    assert "[Start]\n  └──▶ [Check]" in drawn
    assert "  ├ yes ─▶ [Done]" in drawn
    assert "  └ no ─▶ [Retry]" in drawn


def test_sequence_draws_lifelines_and_arrows():
    drawn = draw("sequenceDiagram\n participant A as Alice\n A->>Bob: Hello there\n Bob-->>A: Hi")
    lines = drawn.split("\n")
    assert lines[0].split() == ["Alice", "Bob"]
    assert "Hello there" in lines[1]
    assert "│───" in lines[2] and lines[2].rstrip().endswith("▶│")
    assert "◀" in lines[4]


def test_unsupported_or_odd_sources_are_not_drawn():
    assert draw("pie title x\n a : 1") is None
    assert draw("flowchart TD\n A --> B\n subgraph x\n end") is None
    assert draw("sequenceDiagram\n Alice->>Alice: self") is None
    assert draw("") is None


def test_mermaid_block_in_answer_is_drawn_and_other_blocks_are_not():
    text = rendered("```mermaid\nflowchart LR\n A[Start] --> B[Done]\n```")
    assert "[Start]" in text and "▶ [Done]" in text
    assert "flowchart LR" not in text
    text = rendered("```mermaid\npie title x\n a : 1\n```")
    assert "pie title x" in text


def test_link_with_address_text_shows_its_real_target():
    text = show_link_targets("[bank.example](https://evil.example/x)")
    assert text == "bank.example (https://evil.example/x)"


def test_link_to_same_host_or_plain_words_stays_a_link():
    assert show_link_targets("[docs](https://docs.python.org)") == "[docs](https://docs.python.org)"
    assert show_link_targets("[www.a.com](https://a.com/z)") == "[www.a.com](https://a.com/z)"


def test_non_web_target_of_address_text_is_shown_as_text():
    assert show_link_targets("[x.org](javascript:alert(1))") == "x.org (javascript:alert(1))"


def test_code_block_text_is_not_rewritten():
    text = "```\n[a.com](https://b.com)\n```"
    assert show_link_targets(text) == text


def test_terminal_control_codes_in_answer_are_removed_before_drawing():
    text = rendered("```mermaid\nflowchart LR\n A[\x1b]2;x\x07] --> B[Done]\n```")
    assert "\x1b" not in text and "\x07" not in text
    assert "Done" in text


def test_a_diagram_that_cannot_be_drawn_well_stays_text():
    from anka.cli.ui.diagram import draw

    assert "[]" in draw("graph TD\nA[] --> B")  # An empty label is no error.
    assert draw("graph TD\nA[開始] --> B") is None
    assert draw("graph TD\n" + "A --> B\n" * 100) is None
    assert draw("graph TD\nA -- " + "x " * 5000) is None
