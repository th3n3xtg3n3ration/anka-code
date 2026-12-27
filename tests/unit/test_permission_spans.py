# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An "always" can end: after an hour, a day, or with this run of Anka.

Who could abuse it: a project's file (it cannot write the rules, which live in the data folder),
a model (it never answers; only the user's choice calls grant), a hostile or broken rules file,
two consoles at once (each reads the file before it changes it), an interruption while the file is
written (the old file stays whole), and a clock set back (it gives no rule a longer life). A request
that cannot be taken back by /undo is never kept at all.
"""

import json

import pytest

from anka.agent import permissions
from anka.agent.events import AgentEvents, Approval, Decision
from anka.agent.permissions import Permissions
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore

HOUR = 3600
DAY = 86400
TRIAL = permissions.TRIAL_SECONDS
RULE = "write:pytest -q"


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    fake = Clock(1_000_000.0)
    monkeypatch.setattr(permissions, "clock", fake)
    return fake


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    return root


def test_a_rule_granted_for_an_hour_counts_until_the_hour_is_over(clock, project):
    Permissions(project).grant(RULE, "hour")
    clock.now += HOUR - 1
    assert Permissions(project).allows(RULE)
    clock.now += 2
    assert not Permissions(project).allows(RULE)


def test_a_rule_granted_for_a_day_counts_for_a_day(clock, project):
    Permissions(project).grant(RULE, "day")
    clock.now += DAY - 1
    assert Permissions(project).allows(RULE)
    clock.now += 2
    assert not Permissions(project).allows(RULE)


def confirmed(clock, project, rule):
    """A rule the user tried for a week: after the week, a yes makes it count."""
    Permissions(project).try_rule(rule)
    clock.now += TRIAL + 1
    Permissions(project).grant(rule)
    return Permissions(project)


def test_a_rule_for_good_stays_after_a_shorter_grant_for_the_same_rule(clock, project):
    permitted = confirmed(clock, project, RULE)
    permitted.grant(RULE, "hour")  # A shorter span must not take a forever rule back.
    clock.now += 3 * DAY
    assert Permissions(project).allows(RULE)


def test_a_forever_yes_after_a_timed_one_counts_at_once(clock, project):
    Permissions(project).grant(RULE, "hour")
    Permissions(project).grant(RULE)
    clock.now += 2 * HOUR
    assert Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is None


def test_for_this_run_is_kept_in_memory_only(clock, project):
    first = Permissions(project)
    first.grant(RULE, "chat")
    assert first.allows(RULE)
    assert not Permissions(project).allows(RULE)  # A new run of Anka does not have it.
    assert not first.path.exists()  # Nothing of it is written down.


def test_an_unknown_span_is_refused_and_keeps_nothing(clock, project):
    with pytest.raises(ValueError):
        Permissions(project).grant(RULE, "week")
    assert not Permissions(project).allows(RULE)


def test_an_empty_rule_is_never_granted(clock, project):
    permitted = Permissions(project)
    permitted.grant("", "hour")
    permitted.grant("", "chat")
    assert not permitted.allows("") and permitted.session == []


def test_revoking_takes_back_a_timed_rule(clock, project):
    permitted = Permissions(project)
    permitted.grant(RULE, "hour")
    permitted.revoke(RULE)
    assert not Permissions(project).allows(RULE)


def test_a_clock_set_back_gives_no_rule_a_longer_life(clock, project):
    Permissions(project).grant(RULE, "hour")
    clock.now += 2 * HOUR  # The hour is over, and the rule is seen to be over.
    assert not Permissions(project).allows(RULE)
    clock.now -= 2 * HOUR  # Someone sets the clock back.
    assert not Permissions(project).allows(RULE)


def test_a_clock_set_back_before_the_grant_does_not_extend_it(clock, project):
    start = clock.now
    Permissions(project).grant(RULE, "hour")
    clock.now -= DAY  # Set a day back: the rule still has at most the hour it was given.
    assert Permissions(project).remaining(RULE) <= HOUR
    clock.now = start + HOUR + 1
    assert not Permissions(project).allows(RULE)


def test_a_rules_file_of_another_project_gives_nothing(clock, project, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    Permissions(other).grant(RULE, "day")
    # Even if the file were put where this project looks, it names another project.
    shared = Permissions(project, path=Permissions(other).path)
    assert not shared.allows(RULE)


def test_broken_rules_in_the_file_count_for_nothing(clock, project):
    permitted = Permissions(project)
    permitted.path.parent.mkdir(parents=True, exist_ok=True)
    permitted.path.write_text(
        json.dumps(
            {
                "project": permitted.key,
                "rules": [RULE, "read:ls"],
                "until": {RULE: "soon", "read:ls": True},
                "seen": "later",
            }
        ),
        encoding="utf-8",
    )
    assert not Permissions(project).allows(
        RULE
    )  # A text where a time should be counts for nothing.


def test_a_file_that_is_not_json_gives_no_rule(clock, project):
    permitted = Permissions(project)
    permitted.path.parent.mkdir(parents=True, exist_ok=True)
    permitted.path.write_text("{not json", encoding="utf-8")
    assert not Permissions(project).allows(RULE)


def test_an_interrupted_write_keeps_the_old_file_whole(clock, project, monkeypatch):
    permitted = Permissions(project)
    permitted.grant(RULE, "hour")
    before = permitted.path.read_bytes()

    def broken(target, data):
        raise OSError("the disk went away")

    # A second patch object: undoing it must not undo the clock and the folder of the test.
    breaking = pytest.MonkeyPatch()
    breaking.setattr(permissions, "atomic_write", broken)
    with pytest.raises(OSError):
        permitted.grant("read:ls", "day")
    breaking.undo()
    assert permitted.path.read_bytes() == before
    assert Permissions(project).allows(RULE)


def test_the_time_left_is_shown_for_a_timed_rule(clock, project):
    Permissions(project).grant(RULE, "hour")
    clock.now += 600
    assert Permissions(project).remaining(RULE) == HOUR - 600
    confirmed(clock, project, "read:ls")
    assert Permissions(project).remaining("read:ls") == 0.0


class Answers(AgentEvents):
    def __init__(self, decision):
        self.decision = decision
        self.asked = []

    async def approve(self, request):
        self.asked.append(request)
        return self.decision


def turn_for(project):
    return TurnContext("ask", CheckpointStore(project, project.parent / "state").begin("t"))


async def test_an_answer_for_an_hour_is_kept_for_the_rule_of_the_request(clock, project):
    box = Toolbox(project, Answers(Decision(True, always=True, span="hour")))
    request = Approval("command", "Run this command?", "pytest -q", rule=RULE)
    decision = await box._approve(request)
    box._grant(request, decision, RULE)
    assert Permissions(project).allows(RULE)
    clock.now += 2 * HOUR
    assert not Permissions(project).allows(RULE)


async def test_a_request_that_cannot_be_taken_back_is_never_kept(clock, project):
    box = Toolbox(project, Answers(Decision(True, always=True, span="")))
    request = Approval("command", "Run this command?", "rm -rf x", rule=RULE, remember=False)
    box._grant(request, await box._approve(request), RULE)
    assert not Permissions(project).allows(RULE)


def test_a_rule_tried_first_is_noted_for_a_week_and_does_not_count(clock, project):
    permitted = Permissions(project)
    permitted.try_rule(RULE)
    for _ in range(3):
        assert not Permissions(project).allows(RULE)
    shadow, days = Permissions(project).trial_state(RULE)
    assert shadow == 3 and round(days) == 7
    clock.now += TRIAL - 1
    assert not Permissions(project).allows(RULE)  # Still on trial.


def test_an_always_during_the_trial_ends_it_and_counts_at_once(clock, project):
    Permissions(project).try_rule(RULE)
    assert not Permissions(project).allows(RULE)
    Permissions(project).grant(RULE)
    assert Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is None


def test_after_the_trial_the_rule_waits_for_a_yes(clock, project):
    Permissions(project).try_rule(RULE)
    clock.now += TRIAL + 1
    assert not Permissions(project).allows(RULE)  # Asked, not allowed: the user decides.
    assert Permissions(project).trial_state(RULE) == (0, 0.0)
    Permissions(project).grant(RULE)
    assert Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is None


def test_a_rule_kept_before_trials_existed_still_counts(clock, project):
    path = Permissions(project).path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"project": Permissions(project).key, "rules": [RULE]}), encoding="utf-8"
    )
    assert Permissions(project).allows(RULE)


def test_a_trial_that_a_clock_set_back_does_not_end_early(clock, project):
    start = clock.now
    Permissions(project).try_rule(RULE)
    clock.now -= 3 * DAY  # Set back: the week is still measured from the last time seen.
    assert not Permissions(project).allows(RULE)
    clock.now = start + TRIAL - 10
    assert not Permissions(project).allows(RULE)


def test_a_broken_trial_time_is_over_and_asks_again(clock, project):
    permitted = Permissions(project)
    permitted.path.parent.mkdir(parents=True, exist_ok=True)
    permitted.path.write_text(
        json.dumps({"project": permitted.key, "rules": [RULE], "trial": {RULE: "soon"}}),
        encoding="utf-8",
    )
    assert not Permissions(project).allows(RULE)


def test_revoking_a_rule_on_trial_removes_its_trial(clock, project):
    permitted = Permissions(project)
    permitted.try_rule(RULE)
    permitted.revoke(RULE)
    assert RULE not in Permissions(project).trial and not Permissions(project).allows(RULE)


async def test_an_always_for_a_command_counts_at_once(clock, project):
    box = Toolbox(project, AgentEvents())
    request = Approval("command", "Run this command?", "pytest -q", rule=RULE)
    box._grant(request, Decision(True, always=True), RULE)
    assert Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is None


def test_a_timed_yes_counts_beside_a_trial_and_the_trial_goes_on(clock, project):
    Permissions(project).try_rule(RULE)
    Permissions(project).grant(RULE, "hour")
    assert Permissions(project).allows(RULE)
    clock.now += HOUR + 1
    assert not Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is not None


def test_trying_a_rule_that_is_allowed_for_good_is_refused(clock, project):
    Permissions(project).grant(RULE)
    with pytest.raises(ValueError):
        Permissions(project).try_rule(RULE)
    assert Permissions(project).allows(RULE)


def test_trying_something_that_is_no_rule_is_refused(clock, project):
    with pytest.raises(ValueError):
        Permissions(project).try_rule("nonsense:x")
    with pytest.raises(ValueError):
        Permissions(project).try_rule("")


def test_saving_the_time_does_not_write_back_a_rule_another_console_took_back(clock, project):
    first = Permissions(project)
    first.try_rule(RULE)
    second = Permissions(project)  # Another console, which takes the rule back.
    second.revoke(RULE)
    clock.now += 120  # Long enough that the first one saves the time it has seen.
    first.trial_state(RULE)  # Reads the time without reloading the rules it holds.
    assert RULE not in Permissions(project).rules
    assert not Permissions(project).allows(RULE)


async def test_always_at_the_question_while_on_trial_counts_at_once(clock, project):
    Permissions(project).try_rule(RULE)
    box = Toolbox(project, AgentEvents())
    request = Approval("command", "Run this command?", "pytest -q", rule=RULE)
    box._grant(request, Decision(True, always=True), RULE)
    assert Permissions(project).allows(RULE)
    assert Permissions(project).trial_state(RULE) is None
