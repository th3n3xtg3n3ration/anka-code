# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The end notice: what it says, one notice for several queued tasks, sounds, and no bell there."""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

from anka.cli import notify
from anka.cli.config import ConfigManager
from anka.cli.notify import DONE, Notifier, Result, of_task, of_turn
from anka.execution.validation import passed_count
from anka.execution.worker import TaskWorker
from anka.kernel.store import SUCCEEDED, TaskRecord
from tests.unit.test_worker import FakeExecutor, store  # noqa: F401


def validation(status, output=""):
    return SimpleNamespace(status=SimpleNamespace(value=status), output=output)


def report(status="done", check=None):
    return SimpleNamespace(status=status, validation=check)


def notifier(how, root, monkeypatch, platform="darwin", tool="/usr/bin/tool", sound=False):
    rung, started = [], []
    monkeypatch.setattr(notify.sys, "stdout", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(notify.sys, "platform", platform)
    monkeypatch.setattr(notify.shutil, "which", lambda _name: tool)
    made = Notifier(how, root, lambda: rung.append(1), started.append, sound=sound)
    return made, rung, started


def record(status, **result):
    return TaskRecord(
        id="t1",
        workspace="w",
        description="secret request text",
        budget_usd=1.0,
        approval_mode="Autonomous",
        status=status,
        attempts=1,
        cancel_requested=False,
        created_at=0.0,
        started_at=0.0,
        finished_at=0.0,
        error=None,
        result=result,
    )


def test_passed_count_reads_the_last_summary_of_the_runner():
    assert passed_count("=== 2 passed, 1 failed in 0.3s ===\n5 passed in 1s") == 5
    assert passed_count("Tests: 3 passed, 3 total") == 3
    assert passed_count("no summary here") == 0


def test_a_turn_says_its_result_from_its_report(tmp_path, monkeypatch):
    assert of_turn(report("done", validation("passed", "7 passed in 0.1s"))) == Result(
        "done", "passed", 7
    )
    assert of_turn(report("done", validation("failed", "1 failed"))) == Result("done", "failed")
    assert of_turn(report("done", validation("not_run"))) == DONE
    assert of_turn(report("stopped")) == Result("limit")
    assert of_turn(report("declined")) == Result("stopped")


def test_a_task_says_its_result_from_its_stored_record():
    passed = record(SUCCEEDED, validation="passed", tests_passed=3)
    assert of_task(passed) == Result("done", "passed", 3)
    failed = record("failed", validation="failed")
    assert of_task(failed) == Result("done", "failed")
    assert of_task(record("failed")) == Result("error")
    assert of_task(record("cancelled")) == Result("stopped")


def test_the_notice_words_the_result(tmp_path, monkeypatch):
    desktop, _rung, started = notifier("desktop", tmp_path, monkeypatch)
    desktop.turn_ended(31, Result("done", "passed", 4))
    desktop.turn_ended(31, Result("done", "failed"))
    desktop.turn_ended(31, Result("limit"))
    desktop.turn_failed()
    texts = [command[-2] for command in started]
    name = " · " + notify.folder_name(tmp_path)
    assert texts == [
        "4 tests passed" + name,
        "Tests failed" + name,
        "Anka stopped at a limit" + name,
        "Anka stopped with an error" + name,
    ]


def test_queued_tasks_that_end_together_give_one_notice_with_their_count(tmp_path, monkeypatch):
    desktop, rung, started = notifier("desktop", tmp_path, monkeypatch)
    desktop.task_ended(record(SUCCEEDED, validation="passed", tests_passed=2))
    desktop.task_ended(record("failed", validation="failed"))
    desktop.task_ended(record("failed"))
    desktop.flush()
    assert len(started) == 1
    assert started[0][-2].startswith("Anka finished 3 tasks: 1 passed, 1 failed, 1 stopped")
    assert "secret request text" not in started[0][-2] and rung == []


def test_the_grouping_timer_sends_a_notice_on_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "GROUP_SECONDS", 0.01)
    sent = threading.Event()
    desktop, _rung, started = notifier("desktop", tmp_path, monkeypatch)
    desktop.start = lambda command: (started.append(command), sent.set())
    desktop.task_ended(record(SUCCEEDED))
    assert sent.wait(timeout=10)
    assert len(started) == 1


def test_queued_tasks_never_ring_the_bell(tmp_path, monkeypatch):
    # No program for the desktop: an interactive turn would ring; a queued task must not.
    desktop, rung, started = notifier("desktop", tmp_path, monkeypatch, tool=None)
    desktop.task_ended(record(SUCCEEDED))
    desktop.flush()
    assert (rung, started) == ([], [])
    bell, rung, started = notifier("bell", tmp_path, monkeypatch)
    bell.task_ended(record(SUCCEEDED))
    bell.flush()
    assert (rung, started) == ([], [])


def test_a_sound_is_an_argument_of_the_fixed_script(tmp_path, monkeypatch):
    plain, _rung, started = notifier("desktop", tmp_path, monkeypatch)
    plain.needs_you()
    assert 'sound name "Glass"' not in " ".join(started[0])
    loud, rung, started = notifier("desktop", tmp_path, monkeypatch, sound=True)
    loud.needs_you()
    assert any('sound name "Glass"' in part for part in started[0]) and rung == []


def test_linux_sound_needs_a_notify_send_that_takes_a_sound_name(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "_hints_sound", lambda _tool: True)
    loud, rung, started = notifier("desktop", tmp_path, monkeypatch, "linux", sound=True)
    loud.needs_you()
    assert "--hint=string:sound-name:message-new-instant" in started[0]
    assert started[0].index("--hint=string:sound-name:message-new-instant") < started[0].index("--")
    assert rung == []
    monkeypatch.setattr(notify, "_hints_sound", lambda _tool: False)
    quiet, rung, started = notifier("desktop", tmp_path, monkeypatch, "linux", sound=True)
    quiet.needs_you()
    assert all("--hint" not in part for part in started[0]) and rung == [1]


def test_sound_is_off_by_default_and_a_project_cannot_turn_it_on(tmp_path, monkeypatch):
    home = Path(__import__("os").environ["ANKA_CONFIG_DIR"])
    assert ConfigManager(tmp_path).load_config().notify_sound is False
    (tmp_path / ".anka.yaml").write_text("notify_sound: true\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().notify_sound is False
    (home / "anka.yaml").write_text("notify_sound: true\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().notify_sound is True


async def test_a_finished_queued_task_is_counted_for_the_notice(store, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notify, "GROUP_SECONDS", 60)
    desktop, rung, started = notifier("desktop", tmp_path, monkeypatch)
    for name in ("one", "two"):
        store.submit(tmp_path, name)
    statuses = ["applied", "failed"]
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(statuses, []), notifier=desktop)
    await worker.run()
    desktop.flush()
    assert len(started) == 1
    assert started[0][-2].startswith("Anka finished 2 tasks")
    assert rung == []


def test_the_last_notice_is_given_before_the_process_ends(tmp_path, monkeypatch):
    # The program that shows the notice may be slow to start; the end of the worker waits for it.
    done = threading.Event()

    def slow_program(command):
        def run():
            time.sleep(0.2)  # Slower than the flush itself: only a wait can see it finish.
            done.set()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    monkeypatch.setattr(notify, "GROUP_SECONDS", 60)
    desktop, _rung, _started = notifier("desktop", tmp_path, monkeypatch)
    desktop.start = slow_program
    desktop.task_ended(record(SUCCEEDED))
    desktop.flush(wait=True)
    assert done.is_set()
