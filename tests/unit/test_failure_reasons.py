# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A refused step shows the reason of each file, not only the first line."""

from anka.cli.ui.agent_view import MAX_REASON_LINES, _reason_texts


def _plain(texts):
    return [item.plain for item in texts]


def test_every_file_reason_of_a_refused_step_is_shown():
    content = "nothing was changed; these files failed:\ncart.py: old_text not found\ntests/t.py: is a notebook"
    lines = _plain(_reason_texts(content))
    assert lines[0] == "  ⎿ nothing was changed; these files failed:"
    assert "    cart.py: old_text not found" in lines
    assert "    tests/t.py: is a notebook" in lines


def test_a_long_list_of_reasons_is_cut_with_a_count():
    content = "\n".join(["Error: head"] + [f"f{i}.py: no" for i in range(MAX_REASON_LINES + 5)])
    lines = _plain(_reason_texts(content))
    assert lines[0] == "  ⎿ head"
    assert len(lines) == MAX_REASON_LINES + 1 and lines[-1] == "    … 6 more"


def test_an_empty_reason_still_has_its_mark():
    assert _plain(_reason_texts("")) == ["  ⎿ "]
