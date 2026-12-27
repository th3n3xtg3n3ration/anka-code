# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The warning for a run that has gone silent for long."""

import asyncio
import inspect
from types import SimpleNamespace

import pytest

from anka.agent import engine
from anka.agent.engine import Agent
from anka.agent.events import AgentEvents
from anka.agent.silence import SilenceWatch


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Recorder(AgentEvents):
    def __init__(self):
        self.notices = []
        self.messages = []

    def notice(self, text):
        self.notices.append(text)

    def message(self, text):
        self.messages.append(text)


class Asking(Recorder):
    def __init__(self):
        super().__init__()
        self.release = asyncio.Event()

    async def ask(self, question, options):
        await self.release.wait()
        return "yes"


@pytest.fixture
def clock():
    return Clock()


def test_the_user_is_told_once_when_the_limit_is_reached(clock):
    watch = SilenceWatch(Recorder(), limit=120, clock=clock)
    clock.now += 119
    assert watch.due() is None
    clock.now += 1
    assert watch.due() == 2
    clock.now += 600
    assert watch.due() is None  # The same silence is not reported again.


def test_an_event_ends_the_silence_and_a_new_one_is_news(clock):
    watch = SilenceWatch(Recorder(), limit=120, clock=clock)
    clock.now += 200
    assert watch.due() == 3
    watch.view().message("the model speaks")
    clock.now += 119
    assert watch.due() is None
    clock.now += 1
    assert watch.due() == 2


def test_events_sent_through_the_view_reach_the_real_events(clock):
    recorder = Recorder()
    view = SilenceWatch(recorder, clock=clock).view()
    view.message("hello")
    assert recorder.messages == ["hello"]


def test_a_run_waiting_for_an_answer_is_not_silent(clock):
    async def scenario():
        events = Asking()  # Python 3.9 binds its event to the running loop.
        watch = SilenceWatch(events, limit=120, clock=clock)
        view = watch.view()
        answer = asyncio.ensure_future(view.ask("which file?", ["a", "b"]))
        await asyncio.sleep(0)
        clock.now += 600
        assert watch.due() is None
        events.release.set()
        assert await answer == "yes"
        clock.now += 119  # The answer itself counted as a sign of life.
        assert watch.due() is None
        clock.now += 1
        assert watch.due() == 2

    asyncio.run(scenario())


def test_run_tells_the_user_through_notice(clock):
    recorder = Recorder()
    watch = SilenceWatch(recorder, limit=120, clock=clock)
    clock.now += 300

    async def scenario():
        task = asyncio.ensure_future(watch.run(every=0))
        for _ in range(1000):
            if recorder.notices:
                break
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())
    assert len(recorder.notices) == 1
    assert "5 minutes" in recorder.notices[0]


def test_unknown_names_are_refused_and_plain_values_pass_through(clock):
    class Plain(Recorder):
        label = "tests"

    view = SilenceWatch(Plain(), clock=clock).view()
    assert view.label == "tests"
    with pytest.raises(AttributeError):
        _ = view.no_such_event


def test_the_engine_puts_its_events_back_even_when_the_loop_fails():
    real = AgentEvents()

    async def loop(*_args):
        raise RuntimeError("the model is gone")

    stub = SimpleNamespace(events=real, _loop=loop)

    async def scenario():
        with pytest.raises(RuntimeError):
            await Agent._watched(stub, "request", "model", None, None)

    asyncio.run(scenario())
    assert stub.events is real


def test_the_engine_shows_its_events_during_the_loop():
    real = Recorder()
    seen = []

    async def loop(*_args):
        seen.append(stub.events)
        stub.events.message("working")

    stub = SimpleNamespace(events=real, _loop=loop)
    asyncio.run(Agent._watched(stub, "request", "model", None, None))
    assert seen[0] is not real and real.messages == ["working"]
    assert stub.events is real


def test_every_turn_goes_through_the_watch():
    # The loop is entered only from the watch, so no turn can leave it out.
    source = inspect.getsource(engine)
    assert source.count("self._loop(") == 1
    assert "self._loop(" in inspect.getsource(engine.Agent._watched)
