# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Editing one of several equal places, and what small models get wrong about it."""

import random

import pytest

from anka.agent.arguments import fitted
from anka.agent.edits import edited, edited_all
from anka.agent.tools import TOOL_SPECS, _edit_list, _every, _line
from anka.conversation.tools import ToolError

TWICE = "def a():\n    return 1\n\n\ndef b():\n    return 1\n"
SPEC = next(spec for spec in TOOL_SPECS if spec["name"] == "edit_file")


def test_the_line_says_which_of_several_places_is_meant():
    assert edited(TWICE, "return 1", "return 2", line=6) == TWICE[:-2] + "2\n"
    assert edited(TWICE, "return 1", "return 2", line=2) == TWICE.replace("1", "2", 1)
    crlf = TWICE.replace("\n", "\r\n")
    assert edited(crlf, "return 1", "return 2", line=6) == crlf[:-3] + "2\r\n"


def test_a_line_inside_a_longer_old_text_counts_too():
    text = "x\na\nb\ny\na\nb\n"
    assert edited(text, "a\nb", "c", line=6) == "x\na\nb\ny\nc\n"


def test_the_line_does_not_matter_when_the_text_is_there_once():
    assert edited("a = 1\nb = 2\n", "b = 2", "b = 3", line=77) == "a = 1\nb = 3\n"


@pytest.mark.parametrize("line", [None, 1, 4, 99])
def test_a_line_without_the_text_is_no_guess(line):
    with pytest.raises(ToolError, match="at lines 2, 6") as error:
        edited(TWICE, "return 1", "return 2", line=line)
    assert "6:     return 1" in str(error.value)
    assert "replace_all" not in str(error.value)


def test_two_places_on_one_line_name_it_once():
    with pytest.raises(ToolError, match="occurs 2 times, at line 1; include more"):
        edited("x = a + a\n", "a", "b", line=1)


def test_a_place_that_differs_in_whitespace_is_found_by_its_line():
    text = "if a:\n    go()  \nif b:\n    go()  \n"
    assert edited(text, "    go()\n", "    stop()\n", line=4) == text[:-7] + "stop()\n"


def test_how_models_name_the_line():
    assert [_line({"line": said}) for said in (6, "6", "line 6", "", None, "all")] == [
        *(6, 6, 6),
        *(None, None, None),
    ]
    assert _every({"line": 0}) and _every({"replace_all": True})
    assert not _every({"line": 3}) and not _every({})
    edits = [{"old_text": "a", "new_text": "b", "line": 2}, {"old_text": "c", "line": 0}]
    assert _edit_list({"edits": edits}) == [("a", "b", False, 2), ("c", "", True, 0)]


def test_a_call_without_a_line_or_with_replace_all_stays_valid():
    args, unknown = fitted({"path": "a", "old_text": "b", "new_text": "c"}, SPEC)
    assert not unknown and "line" not in args
    args, unknown = fitted({"path": "a", "replaceAll": "true"}, SPEC)
    assert args["replace_all"] is True and not unknown


def test_several_edits_each_with_its_line():
    edits = [("return 1", "return 2", False, 2), ("return 1", "return 3", False, 6)]
    assert edited_all(TWICE, edits)[0] == TWICE.replace("1", "2", 1)[:-2] + "3\n"


def test_a_deleted_text_that_was_all_of_its_line_takes_the_line_with_it():
    assert edited("a\n    b\nc\n", "b", "") == "a\nc\n"
    assert edited("a\r\n\tb\r\nc\r\n", "b", "") == "a\r\nc\r\n"
    assert edited("a b c\n", " b", "") == "a c\n"
    assert edited("a\nb\nc\n", "b\n", "") == "a\nc\n"
    assert edited("a\nb", "b", "") == "a\n"


def test_line_numbers_copied_on_all_lines_but_the_first():
    old = "def b():\n6:     return 1"
    assert edited(TWICE, old, "def b():\n6:     return 2") == TWICE[:-2] + "2\n"
    assert edited(TWICE, old, "def b():\n    return 2") == TWICE[:-2] + "2\n"


@pytest.mark.parametrize("new", ["def b():\n9:     return 2", "def b():\n6 :     return 2"])
def test_numbers_that_old_text_does_not_explain_stay_out_of_the_file(new):
    with pytest.raises(ToolError):
        edited(TWICE, "def b():\n6:     return 1", new)


def test_an_indentation_that_is_wrong_in_a_consistent_way():
    text = "func main() {\n\tgo()\n}\n"
    old = "func main() {\n\t\tgo()\n\t}"
    new = f"{old}\n\n\tfunc b() {{\n\t\tstop()\n\t}}"
    assert edited(text, old, new) == "func main() {\n\tgo()\n}\n\nfunc b() {\n\tstop()\n}\n"
    with pytest.raises(ToolError, match="indentation"):  # Three deep: not in old_text.
        edited(text, old, f"{old}\n\t\t\tdeep()")


def test_nothing_outside_the_place_changes():
    pick = random.Random(35)
    words = ["a", "b", "  a", "\tb", "", "a b", "7: a"]
    for _ in range(3000):
        lines = [pick.choice(words) for _ in range(pick.randint(3, 9))]
        end = pick.choice(["\n", "\r\n"])
        first = pick.randrange(len(lines))
        last = min(len(lines), first + pick.randint(1, 3))
        old = "\n".join(line.strip() for line in lines[first:last])
        if not old.strip():
            continue
        try:
            after = edited(end.join(lines), old, "NEW", line=first + 1)
        except ToolError:
            continue
        before, _, rest = after.partition("NEW")
        whole = end.join(lines)
        assert whole.startswith(before) and whole.endswith(rest)
        assert whole[len(before) :].count("\n") >= rest.count("\n")
