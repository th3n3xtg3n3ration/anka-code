# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Sub-agents side by side: parallel start, shared budget, cancel, apply_delegated and its refusals."""

import asyncio
import io

import pytest
from rich.console import Console

from anka.agent import engine
from anka.agent.delegation import PooledUsage, SharedBudget, parse_tasks
from anka.agent.policy import USER, Policy, parse_rule
from anka.agent.specialists import find_specialists
from anka.agent.subagents import MAX_HELD_BYTES, MAX_LEDGER, MAX_SUBAGENTS_PER_TURN, SubAgentLedger
from anka.agent.tools import TurnContext
from anka.cli.shell import AnkaInteractiveShell
from anka.conversation.tools import ToolError
from anka.execution.changes import FileChange
from anka.execution.checkpoint import CheckpointStore
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import YES, Recorder, project  # noqa: F401

PARENT = "run the batch"


def first_user(request):
    return next(item.content for item in request.messages if item.role is MessageRole.USER)


def tool_results(request):
    return [item.content for item in request.messages if item.role is MessageRole.TOOL]


class Conversations(ScriptedGateway):
    """One script per conversation, found by a words in its first user message.

    With ``parties``, each sub-agent's first request waits until that many have arrived,
    so the test passes only if they really run at the same time. With ``hold``, they never
    answer, for the cancel test.
    """

    def __init__(self, scripts, cost_usd=0.0, parties=0, hold=False):
        super().__init__(cost_usd=cost_usd)
        self.scripts, self.parties, self.hold = scripts, parties, hold
        self.arrived = 0
        self.all_here = None

    async def execute_request(self, request):
        key = next(key for key in self.scripts if key in first_user(request))
        if key != PARENT and not tool_results(request):
            self.arrived += 1
            if self.all_here is None:
                self.all_here = asyncio.Event()
            if self.arrived == self.parties:
                self.all_here.set()
            if self.hold:
                await asyncio.Event().wait()
            elif self.parties:
                await asyncio.wait_for(self.all_here.wait(), 5)
        self.replies = [self.scripts[key].pop(0)]
        return await super().execute_request(request)


def batch(*tasks):
    return call("delegate", tasks=[dict(zip(("task", "mode"), item)) for item in tasks])


def edit_script(text):
    return [
        [call("read_file", path="cart.py")],
        [call("edit_file", path="cart.py", old_text="return 0", new_text=text)],
        "Changed it.",
    ]


def make_agent(root, scripts, *, answers=(), cost_usd=0.0, parties=0, hold=False, **options):
    events = Recorder(answers=list(answers))
    gateway = Conversations(scripts, cost_usd=cost_usd, parties=parties, hold=hold)
    agent = engine.Agent(gateway, root, events, **options)
    return agent, gateway, events


def reports_of(gateway):
    return [text for request in gateway.requests for text in tool_results(request)]


async def test_three_sub_agents_run_at_the_same_time(project):  # noqa: F811
    scripts = {
        PARENT: [[batch(("task one", "read"), ("task two", "read"), ("task three", "read"))], "ok"],
        "task one": ["one"],
        "task two": ["two"],
        "task three": ["three"],
    }
    agent, gateway, events = make_agent(project, scripts, parties=3)
    report = await agent.run(PARENT, model=MODEL)
    # Each waited for the other two; a sequential run would have timed out.
    assert gateway.all_here.is_set()
    assert [item.status for item in agent.subagents.items] == ["done"] * 3
    result = tool_results(gateway.requests[-1])[0]
    assert result.index("Sub-agent 1 (read) done") < result.index("Sub-agent 2 (read) done")
    assert result.index("Sub-agent 2 (read) done") < result.index("Sub-agent 3 (read) done")
    started = [note for note in events.notes if note.startswith("Sub-agent")]
    assert len(started) == 6 and report.status == "done"


async def test_one_failing_does_not_stop_the_others(project):  # noqa: F811
    scripts = {
        PARENT: [[batch(("task good", "read"), ("task broken", "read"))], "ok"],
        "task good": ["fine"],
        "task broken": [RuntimeError("the model went away")],
    }
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    assert [item.status for item in agent.subagents.items] == ["done", "failed"]
    result = tool_results(gateway.requests[-1])[0]
    assert "fine" in result and "(failed: the model went away)" in result


async def test_shared_budget_stops_the_batch_and_records_it(project):  # noqa: F811
    scripts = {
        PARENT: [[batch(("task a", "read"), ("task b", "read"), ("task c", "read"))], "ok"],
        "task a": ["a"],
        "task b": ["b"],
        "task c": ["c"],
    }
    # 0.1 is spent by the parent first, leaving 0.15 for the three sub-agents together.
    agent, gateway, _events = make_agent(project, scripts, cost_usd=0.1, max_budget_usd=0.25)
    with pytest.raises(RuntimeError, match="budget"):
        await agent.run(PARENT, model=MODEL)
    # The money is enough for one of the three; which one answers first is not fixed.
    assert sorted(item.status for item in agent.subagents.items) == ["budget", "budget", "done"]
    # Only requests already under way when the budget ran out may still finish.
    assert len(gateway.requests) <= 1 + 3


def test_pooled_usage_counts_against_the_pool():
    pool = SharedBudget(0.5)
    usage = PooledUsage(pool)
    from anka.gateway import GatewayResponse

    usage.record(GatewayResponse(text="x", model_name=MODEL, cost_usd=0.3))
    assert not pool.exhausted()
    with pytest.raises(engine.BudgetExceededError):
        usage.record(GatewayResponse(text="x", model_name=MODEL, cost_usd=0.3))
    assert pool.spent == pytest.approx(0.6)
    with pytest.raises(engine.BudgetExceededError):
        usage.check_budget()


async def test_cancel_leaves_no_sub_agent_running(project):  # noqa: F811
    scripts = {
        PARENT: [[batch(("task x", "read"), ("task y", "read"))], "never"],
        "task x": ["x"],
        "task y": ["y"],
    }
    agent, gateway, _events = make_agent(project, scripts, parties=2, hold=True)
    task = asyncio.ensure_future(agent.run(PARENT, model=MODEL))
    while gateway.arrived < 2:
        await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [item.status for item in agent.subagents.items] == ["cancelled", "cancelled"]
    # The next request sweeps up anything a stopped one left behind.
    agent.subagents.begin_request()
    assert all(item.status != "running" for item in agent.subagents.items)


async def test_parent_can_apply_a_write_sub_agent_with_approval_and_undo(project):  # noqa: F811
    scripts = {
        PARENT: [
            [batch(("task fix total", "write"))],
            [call("apply_delegated", number=1)],
            "Done.",
        ],
        "task fix total": edit_script("return sum(items)"),
    }
    agent, _gateway, events = make_agent(project, scripts, answers=[YES])
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done" and report.changed == ["cart.py"]
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")
    assert [request.change.path for request in events.asked] == ["cart.py"]
    CheckpointStore(project).undo()
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")


async def test_ask_mode_asks_once_per_file(project):  # noqa: F811
    script = [
        [call("read_file", path="cart.py")],
        [call("edit_file", path="cart.py", old_text="return 0", new_text="return 1")],
        [call("write_file", path="new.py", content="x = 1")],
        "Done.",
    ]
    scripts = {
        PARENT: [[batch(("task both files", "write"))], [call("apply_delegated", number=1)], "ok"],
        "task both files": script,
    }
    agent, _gateway, events = make_agent(project, scripts, answers=[YES, YES])
    await agent.run(PARENT, model=MODEL, mode="ask")
    assert sorted(request.change.path for request in events.asked) == ["cart.py", "new.py"]
    assert (project / "new.py").read_text(encoding="utf-8") == "x = 1\n"


async def test_deny_rule_on_apply_refuses_only_that_file(project):  # noqa: F811
    script = [
        [call("read_file", path="cart.py")],
        [call("edit_file", path="cart.py", old_text="return 0", new_text="return 9")],
        [call("write_file", path="new.py", content="x = 1")],
        "Done.",
    ]

    def add_deny(_request):
        agent.toolbox.policy = Policy([parse_rule("edit:cart.py", "deny", USER)])
        return [call("apply_delegated", number=1)]

    scripts = {
        PARENT: [[batch(("task deny", "write"))], add_deny, "ok"],
        "task deny": script,
    }
    agent, gateway, events = make_agent(project, scripts, answers=[YES])
    await agent.run(PARENT, model=MODEL)
    result = tool_results(gateway.requests[-1])[-1]
    assert "cart.py: refused" in result and "not allowed" in result
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert (project / "new.py").read_text(encoding="utf-8") == "x = 1\n"
    assert [request.change.path for request in events.asked] == ["new.py"]


async def test_second_sub_agent_on_the_same_file_is_refused(project):  # noqa: F811
    scripts = {
        PARENT: [
            [batch(("task first", "write"), ("task second", "write"))],
            [call("apply_delegated", number=1)],
            [call("apply_delegated", number=2)],
            "ok",
        ],
        "task first": edit_script("return 1"),
        "task second": edit_script("return 2"),
    }
    agent, gateway, _events = make_agent(project, scripts, answers=[YES])
    await agent.run(PARENT, model=MODEL)
    results = tool_results(gateway.requests[-1])
    assert "cart.py: refused, it changed in the project since the copy was made" in results[2]
    assert "return 1" in (project / "cart.py").read_text(encoding="utf-8")


async def test_project_change_since_the_copy_is_refused_not_overwritten(project):  # noqa: F811
    def change_then_apply(_request):
        (project / "cart.py").write_text("changed by the user\n", encoding="utf-8")
        return [call("apply_delegated", number=1)]

    scripts = {
        PARENT: [[batch(("task keep", "write"))], change_then_apply, "ok"],
        "task keep": edit_script("return 5"),
    }
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    assert (
        "changed in the project since the copy was made" in tool_results(gateway.requests[-1])[-1]
    )
    assert (project / "cart.py").read_text(encoding="utf-8") == "changed by the user\n"


async def test_read_mode_and_applied_twice_are_refused(project):  # noqa: F811
    scripts = {
        PARENT: [[batch(("task look", "read"))], [call("apply_delegated", number=1)], "ok"],
        "task look": ["looked"],
    }
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    assert "a read sub-agent, so it changed nothing" in tool_results(gateway.requests[-1])[-1]
    turn = TurnContext(mode="plan", checkpoint=None)
    with pytest.raises(ToolError, match="cannot be changed"):
        await agent.toolbox._apply_delegated({"number": 1}, turn)


async def test_a_specialist_adds_instructions_and_no_rights(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews code\nmodel: some-other-model\n---\n"
        "Always answer with the word BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task check", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task check": ["BANANA"],
    }
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    sub_request = next(r for r in gateway.requests if "task check" in first_user(r))
    assert "BANANA" in sub_request.system_prompt
    assert sub_request.model_name == MODEL
    names = {tool["name"] for tool in sub_request.tools}
    assert names <= {"list_files", "read_file", "search", "code_map"}
    assert "run_command" not in names and "delegate" not in names


def test_unknown_specialist_and_bad_counts_are_refused(project):  # noqa: F811
    agents = find_specialists(project)
    with pytest.raises(ToolError, match="no agent named ghost"):
        parse_tasks({"tasks": [{"task": "x", "mode": "read", "agent": "ghost"}]}, agents)
    with pytest.raises(ToolError, match="1 to 4"):
        parse_tasks({"tasks": [{"task": "x", "mode": "read"}] * 5}, agents)
    assert len(parse_tasks({"task": "x", "mode": "read"}, agents)) == 1


async def test_sub_agents_per_request_are_counted_across_calls(project):  # noqa: F811
    four = [("p1", "read"), ("p2", "read"), ("p3", "read"), ("p4", "read")]
    three = [("q1", "read"), ("q2", "read"), ("q3", "read")]
    scripts = {PARENT: [[batch(*four)], [batch(*three)], "ok"]}
    scripts.update({f"task {name}": ["ok"] for name, _mode in [*four, *three]})
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    # Four started; the three more would make seven, and the limit is six in all.
    assert (
        "the limit is 6 sub-agents per request, and 2 can still start"
        in (tool_results(gateway.requests[-1])[1])
    )
    assert len(agent.subagents.items) == 4
    assert MAX_SUBAGENTS_PER_TURN == 6


def test_ledger_stays_bounded_and_holds_within_limit():
    ledger = SubAgentLedger()
    for number in range(MAX_LEDGER + 20):
        item = ledger.start("read", f"task {number}")
        item.status = "done"
    assert len(ledger.items) == MAX_LEDGER
    big = FileChange("big.bin", b"a", b"x" * (MAX_HELD_BYTES + 1))
    assert ledger.keep(ledger.items[-1], [big]) is False
    small = FileChange("small.txt", b"a", b"b")
    assert ledger.keep(ledger.items[-1], [small]) is True


def test_names_and_file_names_are_cleaned_for_agents_display(project):  # noqa: F811
    agent, _gateway, _events = make_agent(project, {})
    item = agent.subagents.start("write", "fix\x1b[31m total", name="bad\x07name")
    item.status, item.changed = "done", ["cart\x1b.py"]
    buffer = io.StringIO()
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = agent
    shell.console = Console(file=buffer, width=160, color_system=None)
    shell._show_subagents()
    text = buffer.getvalue()
    assert "\x1b" not in text and "\x07" not in text
    assert "cart" in text and "bad" in text


@pytest.mark.parametrize("sandboxed", [False, True])
async def test_write_sub_agent_gets_commands_only_with_a_sandbox(project, monkeypatch, sandboxed):  # noqa: F811
    from anka.agent import subagents

    monkeypatch.setattr(subagents, "commands_isolated", lambda: sandboxed)
    scripts = {
        PARENT: [[batch(("task tests", "write"))], "ok"],
        "task tests": ["ran"],
    }
    agent, gateway, _events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    sub_request = next(r for r in gateway.requests if "task tests" in first_user(r))
    names = {tool["name"] for tool in sub_request.tools}
    assert ("run_command" in names) is sandboxed
    assert "delegate" not in names and "apply_delegated" not in names


async def test_the_batch_line_shows_running_sub_agents(project):  # noqa: F811
    from tests.unit.test_agent import Recorder as Base

    lines = []

    class Watching(Base):
        def working(self, label):
            lines.append(label)

    scripts = {
        PARENT: [[batch(("task look", "read"))], "ok"],
        "task look": [call("search", pattern="total"), "found it"],
    }
    events = Watching()
    gateway = Conversations(scripts)
    agent = engine.Agent(gateway, project, events)
    await agent.run(PARENT, model=MODEL)
    assert any(label.startswith("Sub-agents: #1 read: search") for label in lines)
    assert any("#1 done" in label for label in lines)


def test_applied_changes_leave_room_for_later_ones():
    from anka.agent.subagents import MAX_HELD_BYTES, SubAgentLedger
    from anka.execution.changes import FileChange

    ledger = SubAgentLedger()
    big = [FileChange("a.txt", None, b"x" * (MAX_HELD_BYTES - 10))]
    first, second = ledger.start("write", "one"), ledger.start("write", "two")
    assert ledger.keep(first, big)
    assert not ledger.keep(second, big)
    ledger.release(first)
    assert ledger.keep(second, big)
