# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/copy picture: an answer as an SVG picture; escaped, keys masked, long answers capped."""

import xml.etree.ElementTree as ET

from anka.cli import picture

SVG = "{http://www.w3.org/2000/svg}"


def texts(document):
    root = ET.fromstring(document)
    return [node.text or "" for node in root.iter(f"{SVG}text")]


def test_the_picture_is_a_valid_svg_with_the_answer_text():
    document = picture.svg("Added the total.\nTests pass.")
    assert document.startswith("<svg") or "<svg" in document
    assert texts(document) == ["Added the total.", "Tests pass."]


def test_markup_in_the_answer_is_escaped_not_run():
    document = picture.svg("<script>alert(1)</script> & more")
    assert "<script>" not in document
    assert texts(document) == ["<script>alert(1)</script> & more"]


def test_keys_are_masked_in_the_picture():
    secret = "sk-ant-api03-" + "b" * 30
    document = picture.svg(f"the key is {secret}")
    assert secret not in document and "[redacted]" in document


def test_long_lines_wrap_inside_the_width():
    lines = picture.wrapped("word " * 200)
    assert len(lines) > 1 and all(len(line) <= picture.WIDTH_CHARS for line in lines)


def test_a_very_long_answer_is_capped_and_says_so():
    lines = picture.wrapped("\n".join(f"line {number}" for number in range(1000)))
    assert len(lines) == picture.MAX_LINES + 1 and lines[-1] == "[…]"


def test_control_codes_do_not_reach_the_picture():
    assert "\x1b" not in picture.svg("red \x1b[31m text")


def test_code_fence_marks_are_not_drawn_but_the_code_is():
    from anka.cli import picture

    text = "Here:\n\n```python\ndef total(items):\n    return 0\n```\n"
    drawn = "".join(picture.svg(text).split("<text")[1:])
    assert "```" not in drawn and "def total" in drawn


def test_a_short_answer_gets_a_picture_that_fits_its_text():
    import re

    from anka.cli import picture

    svg = picture.svg("Yes.")
    width = int(re.search(r'width="(\d+)"', svg).group(1))
    assert width < 400  # Not the full text width for one word.
    assert width >= picture.MIN_CHARS * picture.CHAR_WIDTH
