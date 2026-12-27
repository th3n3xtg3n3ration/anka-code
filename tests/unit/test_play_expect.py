# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A step never passes on an empty page without having looked for something; later steps wait."""

import threading

import pytest

from anka.agent import pages, play
from tests.unit.test_play_scripted import Scripted

# Steps that do not look at the page: opening, a picture, a key. They are not judged here.
NOT_LOOKING = {"open", "picture", "press"}
FIELDS = [{}, {"target": "Saved"}, {"text": "Saved"}, {"target": "Saved", "text": "Saved"}]


def _cases():
    for action in play.ACTIONS:
        for fields in FIELDS:
            if action == "expect":
                for kind in play.EXPECTS:
                    extra = {"count": 0} if kind == "count" else {}
                    yield {"action": action, "expect": kind, **fields, **extra}
            else:
                yield {
                    "action": action,
                    **fields,
                    **({"text": "Enter"} if action == "press" else {}),
                }


def _empty_page(stop):
    result = pages.Look()
    return pages.Page(Scripted(), result, 800, "", lambda path: True, stop, True)


@pytest.mark.parametrize(
    "raw", list(_cases()), ids=lambda raw: "-".join(sorted(raw)) + ":" + raw["action"]
)
def test_no_step_passes_on_an_empty_page_without_looking_for_something(raw, monkeypatch):
    try:
        steps = play.parse([raw])
    except play.PlayError:
        return  # Refused before anything runs: the answer says what is missing.
    stop = threading.Event()
    stop.set()  # The page counts as at rest at once.
    monkeypatch.setattr(
        play, "WAIT_LIMIT", 0.0
    )  # A wait ends at once too; the run itself is not stopped.
    report = play.run(_empty_page(stop), steps, lambda url: url, threading.Event())
    step = steps[0]
    if step.action in NOT_LOOKING:
        return
    if step.action == "expect" and step.expect in ("gone", "count"):
        # Nothing there is what these two say: gone passes, and count passes at zero.
        assert report.passed == (step.expect == "gone" or step.count == 0), raw
        return
    assert not report.passed, raw


def test_a_check_without_a_text_to_look_for_is_refused():
    with pytest.raises(play.PlayError):
        play.parse([{"action": "expect", "expect": "text"}])
    stop = threading.Event()
    stop.set()
    steps = play.parse([{"action": "expect", "expect": "text", "text": "Saved"}])
    report = play.run(_empty_page(stop), steps, lambda url: url, stop)
    assert not report.passed


def test_the_steps_after_a_failed_one_are_not_tried():
    stop = threading.Event()
    stop.set()
    steps = play.parse(
        [
            {"action": "click", "target": "Missing"},
            {"action": "expect", "expect": "text", "text": "Saved"},
        ]
    )
    report = play.run(_empty_page(stop), steps, lambda url: url, stop)
    assert [item.done for item in report.outcomes] == [False, False]
    assert report.outcomes[1].tried is False
    assert "not tried" in play.render(report, 800)[0]
    assert not report.passed


def test_a_field_is_only_said_to_be_empty_when_the_step_says_so():
    step = {"action": "expect", "expect": "value", "target": "Item"}
    with pytest.raises(play.PlayError, match="empty field"):
        play.parse([step])
    [parsed] = play.parse([{**step, "text": ""}])
    assert play._record(parsed) == {**step, "text": ""}  # Kept, and read again, as it was.


def test_an_empty_secret_hides_nothing():
    assert play._hidden("Saved", ["", "x"]) == "Saved"
