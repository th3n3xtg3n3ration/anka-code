# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The Python library on the engine of `anka run`, with a fake engine and no model."""

import asyncio
import re
import threading
from pathlib import Path

import pytest

from anka import library
from anka.execution.autonomous import TaskOutcome
from anka.library import AsyncRun, Run

DOCS = Path(__file__).resolve().parents[2] / "docs" / "library.md"


class FakeEngine:
    """Behaves like the executor of `anka run` in the few ways the library uses."""

    def __init__(self, root_path, console, model_name, input_reader):
        self.root_path = root_path
        self.input_reader = input_reader
        self.view = None
        self.secrets = []
        self.task_id = ""
        self.last_outcome = None
        self.replies = []

    async def execute_autonomous_task(
        self, user_prompt, approval_mode="Safe", max_budget_usd=None, images=(), follow_up=False
    ):
        assert approval_mode in {"Safe", "Autonomous", "Plan"}
        self.view.message(f"working on {user_prompt}")
        if user_prompt == "ask":
            self.replies.append(await self.input_reader("Run the tests?"))
        if user_prompt == "forever":
            await asyncio.Event().wait()
        self.last_outcome = TaskOutcome(status="planned", text="done")
        return True


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(library, "AutonomousExecutor", FakeEngine)
    monkeypatch.setattr(library, "known_secrets", lambda: [])
    return FakeEngine


def kinds(events):
    return [event["type"] for event in events]


def test_run_gives_its_events_and_result(engine, tmp_path):
    run = Run("fix it", root=tmp_path).start()
    events = list(run.events())
    assert kinds(events) == ["start", "message", "end"]
    assert events[1]["text"] == "working on fix it"
    assert run.wait(timeout=30)["status"] == "planned"


def test_run_answers_a_question(engine, tmp_path):
    run = Run("ask", root=tmp_path).start()
    answered = []
    for event in run.events():
        if event["type"] == "question":
            assert event["text"] == "Run the tests?"
            answered.append(run.answer("yes"))
    assert answered == [True]
    assert run.wait(timeout=30)["status"] == "planned"


def test_answer_without_a_question_is_refused(engine, tmp_path):
    run = Run("fix it", root=tmp_path).start()
    list(run.events())
    assert run.answer("yes") is False


def test_stop_ends_a_run_that_waits_forever(engine, tmp_path):
    run = Run("forever", root=tmp_path).start()

    def follow():
        for event in run.events():
            if event["type"] == "start":
                run.stop()

    # The reader runs apart, so a stop that does nothing fails here instead of hanging.
    reader = threading.Thread(target=follow, daemon=True)
    reader.start()
    reader.join(30)
    assert not reader.is_alive()
    assert run.wait(timeout=30)["status"] == "stopped"


def test_wait_times_out_while_the_run_is_going(engine, tmp_path):
    run = Run("forever", root=tmp_path).start()
    with pytest.raises(TimeoutError):
        run.wait(timeout=0.01)
    run.stop()
    assert run.wait(timeout=30)["status"] == "stopped"


def test_async_run_gives_events_and_answers(engine, tmp_path):
    async def main():
        run = AsyncRun("ask", root=tmp_path)
        await run.start()
        seen = []
        async for event in run.events():
            seen.append(event["type"])
            if event["type"] == "question":
                assert await run.answer("yes")
        return seen, await run.wait(timeout=30)

    seen, result = asyncio.run(main())
    assert seen[0] == "start" and "question" in seen and seen[-1] == "end"
    assert result["status"] == "planned"


def test_async_stop_ends_the_run(engine, tmp_path):
    async def main():
        run = AsyncRun("forever", root=tmp_path)
        await run.start()
        async for event in run.events():
            if event["type"] == "start":
                await run.stop()
        return await run.wait(timeout=30)

    # A stop that does nothing ends in a timeout, not in a hang.
    assert asyncio.run(asyncio.wait_for(main(), 30))["status"] == "stopped"


def test_bad_arguments_are_refused_before_anything_starts(engine, tmp_path):
    with pytest.raises(ValueError):
        Run("x", root=tmp_path / "missing")
    with pytest.raises(ValueError):
        Run("x", root=tmp_path, approval="Yolo")
    with pytest.raises(ValueError):
        Run("   ", root=tmp_path)
    with pytest.raises(ValueError):
        Run("x", root=tmp_path, budget=0)


def test_a_run_is_started_once(engine, tmp_path):
    run = Run("fix it", root=tmp_path).start()
    with pytest.raises(RuntimeError):
        run.start()
    list(run.events())


def test_the_examples_in_the_docs_run(engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, re.S)
    assert len(blocks) == 3
    failed = []

    def run_block(code):
        try:
            exec(compile(code, "docs/library.md", "exec"), {"__name__": "example"})
        except BaseException as exc:  # Reported below, in the test's own thread.
            failed.append(exc)

    for block in blocks:
        failed.clear()

        # Apart, so an example that never ends fails the test instead of hanging it.
        worker = threading.Thread(target=run_block, args=(block,), daemon=True)
        worker.start()
        worker.join(60)
        assert not worker.is_alive(), "an example of the docs does not end"
        if failed:
            raise failed[0]


def test_the_real_engine_is_built_the_same_way_as_anka_run(tmp_path, monkeypatch):
    # Nothing runs here: the real executor is only built, so no model is called.
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    from anka.execution.autonomous import AutonomousExecutor

    found = library._Engine("x", tmp_path, 5.0, "autonomous", None)
    found.build(lambda event: None)
    assert isinstance(found.executor, AutonomousExecutor)
    assert found.executor.task_id == found.task_id
    assert found.executor.view is not None


def test_a_stop_that_comes_as_the_run_ends_is_quiet(engine):
    import asyncio
    from types import SimpleNamespace

    from anka import library

    held = object.__new__(next(v for v in vars(library).values() if hasattr(v, "cancel")))
    held.loop = asyncio.new_event_loop()
    held.loop.close()
    held.task_running = SimpleNamespace(cancel=lambda: None)
    held.cancel()
