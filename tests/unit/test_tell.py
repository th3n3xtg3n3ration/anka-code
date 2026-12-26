# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The user hears what was found and what comes next, and the work does not stop for it."""

from anka.agent import engine
from tests.scripted import call
from tests.unit.test_agent import make


def look(number):
    return call("search", pattern=f"word{number}")


def told(gateway):
    return [
        item.content for item in gateway.requests[-1].messages if engine.TELL_NOTE in item.content
    ]


async def run(tmp_path, *replies, request="Look at the code"):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    agent, gateway, _events = make(tmp_path, *replies)
    return await agent.run(request, model="scripted", mode="auto"), gateway


async def test_a_silent_model_is_asked_for_a_word_with_the_last_result(tmp_path):
    _report, gateway = await run(tmp_path, *[look(n) for n in range(5)], "Done.")
    notes = told(gateway)
    assert len(notes) == 1 and notes[0].endswith(engine.TELL_NOTE)
    assert engine.TELL_NOTE in gateway.requests[-1].messages[-1].content


async def test_a_short_task_is_left_alone(tmp_path):
    _report, gateway = await run(tmp_path, *[look(n) for n in range(4)], "Done.")
    assert not told(gateway)


async def test_a_model_that_never_tells_is_asked_twice_only(tmp_path):
    _report, gateway = await run(tmp_path, *[look(n) for n in range(18)], "Done.")
    assert len(told(gateway)) == 2


async def test_telling_without_the_call_does_not_end_the_work(tmp_path):
    for said in ("Found x in a.py. Next I look at b.py.", "x burada. Şimdi b.py'ye bakacağım."):
        report, gateway = await run(tmp_path, *[look(n) for n in range(5)], said, "All is well.")
        assert report.text == "All is well."
        assert gateway.requests[-1].messages[-1].content == engine.GO_ON_NOTE


async def test_an_answer_after_the_note_ends_the_work(tmp_path):
    for said in ("x is set once, in a.py:1.", "Kod düzgün çalışıyor.", "Should I change it?"):
        report, gateway = await run(tmp_path, *[look(n) for n in range(5)], said)
        assert report.text == said and len(gateway.requests) == 6
