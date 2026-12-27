# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""read_batch: several reads in one step, same rights as alone, each result cut, no writes."""

from anka.agent import tools as tools_module
from anka.agent.profile import wanted_tools
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401  (the fixture)


async def test_reads_come_back_in_order(project):  # noqa: F811
    (project / "a.txt").write_text("alpha\n", encoding="utf-8")
    (project / "b.txt").write_text("beta\n", encoding="utf-8")
    batch = call(
        "read_batch",
        calls=[
            {"tool": "read_file", "arguments": {"path": "b.txt"}},
            {"tool": "read_file", "arguments": {"path": "a.txt"}},
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read both", model=MODEL)
    text = gateway.results()[0]
    assert text.index("beta") < text.index("alpha")
    assert "[1. read_file]" in text and "[2. read_file]" in text


async def test_a_write_in_a_batch_is_refused_and_nothing_changes(project):  # noqa: F811
    (project / "a.txt").write_text("alpha\n", encoding="utf-8")
    batch = call(
        "read_batch",
        calls=[
            {
                "tool": "edit_file",
                "arguments": {"path": "a.txt", "old_text": "alpha", "new_text": "x"},
            }
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    report = await agent.run("change it", model=MODEL)
    assert report.changed == []
    assert (project / "a.txt").read_text(encoding="utf-8") == "alpha\n"
    assert "read_batch runs only" in gateway.results()[0]


async def test_a_failed_call_does_not_stop_the_others(project):  # noqa: F811
    (project / "a.txt").write_text("alpha\n", encoding="utf-8")
    batch = call(
        "read_batch",
        calls=[
            {"tool": "read_file", "arguments": {"path": "missing.txt"}},
            {"tool": "read_file", "arguments": {"path": "a.txt"}},
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read", model=MODEL)
    text = gateway.results()[0]
    assert "alpha" in text and "missing.txt" in text


async def test_a_path_outside_the_project_is_refused_like_alone(project):  # noqa: F811
    batch = call(
        "read_batch", calls=[{"tool": "read_file", "arguments": {"path": "../../etc/passwd"}}]
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read", model=MODEL)
    assert "root:" not in gateway.results()[0]


async def test_too_many_calls_are_refused(project):  # noqa: F811
    calls = [{"tool": "list_files", "arguments": {}}] * (tools_module.MAX_BATCH_CALLS + 1)
    agent, gateway, _events = make(project, call("read_batch", calls=calls), "Done.")
    await agent.run("read", model=MODEL)
    assert "at most" in gateway.results()[0]


async def test_a_malformed_batch_is_an_error(project):  # noqa: F811
    agent, gateway, _events = make(project, call("read_batch", calls="read_file"), "Done.")
    await agent.run("read", model=MODEL)
    assert "calls must be a list" in gateway.results()[0]


async def test_each_result_and_the_whole_are_cut(project):  # noqa: F811
    (project / "big.txt").write_text("x" * 50_000 + "\n", encoding="utf-8")
    one = {"tool": "read_file", "arguments": {"path": "big.txt"}}
    agent, gateway, _events = make(project, call("read_batch", calls=[one] * 5), "Done.")
    await agent.run("read", model=MODEL)
    text = gateway.results()[0]
    assert len(text) <= tools_module.MAX_BATCH_TOTAL + 200
    assert "left out, the batch is full" in text


def test_the_tool_is_offered_only_when_the_request_asks_for_several_reads():
    assert "read_batch" in wanted_tools("read several files and compare them", "read")
    assert "read_batch" not in wanted_tools("fix the total function", "write")


async def test_one_long_result_is_cut_on_its_own(project):  # noqa: F811
    (project / "big.txt").write_text("y" * 20_000 + "\n", encoding="utf-8")
    one = {"tool": "read_file", "arguments": {"path": "big.txt"}}
    agent, gateway, _events = make(project, call("read_batch", calls=[one]), "Done.")
    await agent.run("read", model=MODEL)
    text = gateway.results()[0]
    assert len(text) <= tools_module.MAX_BATCH_RESULT + 200
    assert "characters left out" in text


async def test_a_later_call_runs_for_each_path_an_earlier_search_found(project):  # noqa: F811
    (project / "a.py").write_text("needle = 1\n", encoding="utf-8")
    (project / "b.py").write_text("needle = 2\n", encoding="utf-8")
    (project / "c.py").write_text("other\n", encoding="utf-8")
    batch = call(
        "read_batch",
        calls=[
            {"tool": "search", "arguments": {"pattern": "needle"}},
            {"tool": "read_file", "each": "$1.paths", "arguments": {"path": "$item"}},
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read the matches", model=MODEL)
    text = gateway.results()[0]
    assert "needle = 1" in text and "needle = 2" in text
    assert "other" not in text


async def test_the_filter_keeps_the_paths_with_a_text_and_limits_them(project):  # noqa: F811
    for name, text in (
        ("test_a.py", "needle A\n"),
        ("test_b.py", "needle B\n"),
        ("lib.py", "needle L\n"),
    ):
        (project / name).write_text(text, encoding="utf-8")
    batch = call(
        "read_batch",
        calls=[
            {"tool": "search", "arguments": {"pattern": "needle"}},
            {
                "tool": "read_file",
                "each": "$1.paths",
                "filter": {"contains": "test_", "limit": 1},
                "arguments": {"path": "$item"},
            },
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read the tests", model=MODEL)
    text = gateway.results()[0]
    reads = "".join(text.split("[2. read_file]")[1:])
    assert "needle L" not in reads
    assert ("needle A" in reads) != ("needle B" in reads)  # Exactly one test file, as limit says.


async def test_a_reference_to_a_later_or_missing_call_is_refused(project):  # noqa: F811
    batch = call(
        "read_batch",
        calls=[{"tool": "read_file", "each": "$2.paths", "arguments": {"path": "$item"}}],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read", model=MODEL)
    assert "earlier call" in gateway.results()[0]


async def test_a_filter_with_unknown_keys_is_refused(project):  # noqa: F811
    batch = call(
        "read_batch",
        calls=[
            {"tool": "list_files", "arguments": {}},
            {
                "tool": "read_file",
                "each": "$1.paths",
                "filter": {"regex": ".*"},
                "arguments": {"path": "$item"},
            },
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("read", model=MODEL)
    assert "filter takes only" in gateway.results()[0]


def test_paths_come_from_search_and_listing_lines_only():
    from anka.agent import batch

    assert batch.paths_of("search", "src/a.py:3: x = 1\nsrc/a.py:9: y\nb.md:1: z") == [
        "src/a.py",
        "b.md",
    ]
    assert batch.paths_of("list_files", "a.py\nsub/b.py\n[12 more files]") == ["a.py", "sub/b.py"]
    assert batch.paths_of("read_file", "x.py:1: text") == []
