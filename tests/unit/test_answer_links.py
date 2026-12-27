# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Links in an answer: clicked when the terminal knows the link code; only http and https."""

from io import StringIO

from rich.console import Console

from anka.cli.ui.style import AnswerMarkdown, show_link_targets


def terminal(markdown: str) -> str:
    stream = StringIO()
    console = Console(
        file=stream,
        width=80,
        color_system="truecolor",
        force_terminal=True,
        legacy_windows=False,  # An old Windows console has no link code; it is not asked here.
    )
    console.print(AnswerMarkdown(markdown))
    return stream.getvalue()


def test_a_web_link_gets_a_clickable_link_code():
    out = terminal("See [the docs](https://example.org/a) now.")
    assert "\x1b]8;" in out and "https://example.org/a" in out
    assert "the docs" in out


def test_a_javascript_link_never_gets_a_link_code():
    out = terminal("Open [bad](javascript:alert(1)) here.")
    assert "\x1b]8;" not in out and "javascript:" not in out.replace("(javascript:alert(1))", "")


def test_a_file_link_never_gets_a_link_code():
    assert "\x1b]8;" not in terminal("Open [the file](file:///etc/passwd) here.")


def test_a_non_web_target_is_written_out_as_text():
    assert show_link_targets("[the file](file:///etc/passwd)") == "the file (file:///etc/passwd)"


def test_a_label_that_is_an_address_shows_the_real_target():
    assert show_link_targets("[bank.example](https://evil.example/x)") == (
        "bank.example (https://evil.example/x)"
    )


def test_an_address_label_to_the_same_host_stays_a_link():
    assert show_link_targets("[docs.python.org](https://docs.python.org/3)") == (
        "[docs.python.org](https://docs.python.org/3)"
    )
