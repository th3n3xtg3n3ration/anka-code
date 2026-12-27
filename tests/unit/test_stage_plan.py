# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A plan the model writes for the user's words: checked, repaired once, then stage by stage."""

import pytest

from anka.agent import stage_plan
from anka.agent.stages import StageError

GOOD = "## Read the cart\nAim: the cart code is read\nProves: test -f cart.py\n\n## Fix the total\nAim: the total counts quantity\nProves: test -f fixed.txt\n"
ONE_STAGE = "## Only one\nAim: a single stage\nProves: test -f a.txt\n"


def scripted(*answers):
    """A stand-in model: answers in order; it records each prompt it was given."""
    seen = []

    async def send(system, text):
        seen.append((system, text))
        return answers[len(seen) - 1]

    return send, seen


async def test_a_good_plan_is_taken_as_it_is_written():
    send, seen = scripted(GOOD)
    assert "## Fix the total" in await stage_plan.write(send, "fix the cart")
    assert len(seen) == 1 and "<task>\nfix the cart\n</task>" in seen[0][1]


async def test_a_refused_plan_gets_one_repair_round_with_the_checkers_message():
    send, seen = scripted(ONE_STAGE, GOOD)
    text = await stage_plan.write(send, "fix the cart")
    assert "## Read the cart" in text
    assert "A plan has" in seen[1][1]


async def test_when_repair_fails_the_model_is_asked_stage_by_stage():
    one = "## Read\nAim: read it\nProves: test -f a\n"
    two = "## Fix\nAim: fix it\nProves: test -f b\n"
    send, seen = scripted(ONE_STAGE, ONE_STAGE, one, two, "END")
    text = await stage_plan.write(send, "fix the cart")
    assert text.count("## ") == 2 and "Aim: fix it" in text
    assert (
        "Stages written so far: Read" in seen[-2][1] or "Stages written so far: Read" in seen[3][1]
    )


async def test_a_plan_of_seven_stages_is_refused_even_when_the_parser_takes_it():
    seven = "".join(f"## S{n}\nAim: a{n}\nProves: test -f f{n}\n\n" for n in range(7))
    send, _seen = scripted(seven, seven, "END")
    with pytest.raises(StageError, match="2 to 6"):
        await stage_plan.write(send, "a big task")


async def test_nothing_usable_is_said_plainly():
    send, _seen = scripted("sorry", "sorry", "no", "END")
    with pytest.raises(StageError):
        await stage_plan.write(send, "fix the cart")


def test_a_single_stage_needs_all_three_parts():
    with pytest.raises(StageError, match="Aim"):
        stage_plan._one("## Title only\n")
