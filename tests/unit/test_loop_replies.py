# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Replies that end too early: a promise to edit with no edit, a cut-off answer, the last step."""

import subprocess

import pytest

from anka.agent import engine
from tests.scripted import Cut, call
from tests.unit.test_agent import GOOD_EDIT, make

READ = call("read_file", path="cart.py")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def last_request_ends_with(gateway, note):
    return gateway.requests[-1].messages[-1].content == note


def notes_sent(gateway, note):
    return sum(1 for item in gateway.requests[-1].messages if item.content == note)


async def test_a_promised_edit_with_no_change_gets_one_note(project):
    replies = ["I will now edit cart.py to return the sum.", "Done."]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("fix the total", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "Done.")
    assert len(gateway.requests) == 2
    assert last_request_ends_with(gateway, engine.INTENT_NOTE)


async def test_a_turkish_promise_with_no_change_gets_the_note(project):
    replies = ["Şimdi düzenleyeceğim.", "Bitti."]
    agent, gateway, _events = make(project, *replies)
    await agent.run("toplamı düzelt", model="scripted", mode="auto")
    assert len(gateway.requests) == 2
    assert last_request_ends_with(gateway, engine.INTENT_NOTE)


async def test_a_plain_answer_that_is_not_a_promise_gets_no_note(project):
    agent, gateway, _events = make(project, "I will explain the cause first: it ignores items.")
    report = await agent.run("fix the total", model="scripted", mode="auto")
    assert report.status == "done" and len(gateway.requests) == 1


async def test_a_question_gets_no_note(project):
    agent, gateway, _events = make(project, "I will now edit cart.py.")
    report = await agent.run("How does total work?", model="scripted", mode="auto")
    assert report.status == "done" and len(gateway.requests) == 1


async def test_a_question_to_the_user_in_the_reply_gets_no_note(project):
    reply = "I will now edit cart.py. Shall I go on?"
    agent, gateway, _events = make(project, reply)
    await agent.run("fix the total", model="scripted", mode="auto")
    assert len(gateway.requests) == 1


async def test_read_only_modes_get_no_note(project):
    agent, gateway, _events = make(project, "I will now edit cart.py.")
    await agent.run("fix the total", model="scripted", mode="plan")
    assert len(gateway.requests) == 1


async def test_a_promise_after_a_change_gets_no_note(project):
    replies = [READ, GOOD_EDIT, "I will now edit the tests.", "Done."]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("fix the total", model="scripted", mode="auto")
    assert (report.status, report.changed) == ("done", ["cart.py"])
    assert not any(
        engine.INTENT_NOTE in str(item.content) for item in gateway.requests[-1].messages
    )


async def test_a_code_block_presented_as_the_change_gets_the_note(project):
    reply = "Here is the fix:\n```python\ndef total(items):\n    return sum(items)\n```"
    agent, gateway, _events = make(project, reply, "Done.")
    await agent.run("fix the total", model="scripted", mode="auto")
    assert len(gateway.requests) == 2
    assert last_request_ends_with(gateway, engine.INTENT_NOTE)


async def test_a_code_example_in_an_answer_gets_no_note(project):
    reply = "The sum works like this:\n```python\nprint(sum([1, 2]))\n```"
    agent, gateway, _events = make(project, reply)
    await agent.run("fix the total", model="scripted", mode="auto")
    assert len(gateway.requests) == 1


async def test_the_intent_note_comes_once_per_request(project):
    replies = ["I will now edit cart.py.", "I will now edit cart.py.", "never reached"]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("fix the total", model="scripted", mode="auto")
    # The second promise is taken as the answer: the note was given once.
    assert (report.status, report.text) == ("done", "I will now edit cart.py.")
    assert len(gateway.requests) == 2
    assert notes_sent(gateway, engine.INTENT_NOTE) == 1


async def test_a_cut_off_reply_is_not_accepted_as_done(project):
    replies = [Cut("The total is"), "The total is sum(items)."]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("explain the total", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "The total is sum(items).")
    assert len(gateway.requests) == 2
    assert last_request_ends_with(gateway, engine.CUT_OFF_NOTE)


async def test_a_cut_off_reply_is_accepted_after_three_notes(project):
    replies = [Cut(f"part {number}") for number in range(1, 5)]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("explain the total", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "part 4")
    assert len(gateway.requests) == 4
    assert notes_sent(gateway, engine.CUT_OFF_NOTE) == 3


async def test_the_last_step_is_announced(project):
    agent, gateway, _events = make(project, call("list_files"), "Done.")
    agent.max_steps = 2
    report = await agent.run("look", model="scripted", mode="auto")
    assert (report.status, report.text) == ("done", "Done.")
    assert last_request_ends_with(gateway, engine.LAST_STEP_NOTE)


async def test_a_request_that_runs_out_of_steps_gets_the_checks_once(project):
    agent, gateway, events = make(project, READ, GOOD_EDIT, "never reached", validate=True)
    agent.max_steps = 2
    report = await agent.run("fix the total", model="scripted", mode="auto")
    assert report.status == "stopped" and len(gateway.requests) == 2
    assert report.changed == ["cart.py"]
    assert report.validation is not None  # The tests ran once, after the last step.
    assert not any("Automatic check" in item.content for item in gateway.requests[-1].messages)
    assert any("very many steps" in note for note in events.notes)


@pytest.mark.parametrize(
    "reply",
    [
        "I will write a short summary of the cause.",
        "I will update you on what I found.",
        "I'll change my approach and explain why.",
        "Bir özet yazacağım.",
    ],
)
async def test_ordinary_prose_with_a_verb_is_not_a_promise(project, reply):
    agent, gateway, _events = make(project, reply)
    report = await agent.run("fix the total", model="scripted", mode="auto")
    assert report.status == "done" and len(gateway.requests) == 1


async def test_i_will_now_change_is_a_promise(project):
    agent, gateway, _events = make(project, "I will now change cart.py.", "Done.")
    await agent.run("fix the total", model="scripted", mode="auto")
    assert len(gateway.requests) == 2 and last_request_ends_with(gateway, engine.INTENT_NOTE)
