# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""rewrite_code: Python code found by its shape; the pattern and the rewrite are checked first."""

import pytest

from anka.agent import shape
from anka.agent.profile import wanted_tools
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, project  # noqa: F401  (the fixture)

SOURCE = 'import os\nx = d.get("a", None)\ny = d.get("b", None) + d.get(k, None)\n'


def test_a_name_stands_for_any_expression_and_is_rewritten():
    after, count = shape.rewrite(SOURCE, "$d.get($k, None)", "$d.get($k)")
    assert count == 3
    assert after == 'import os\nx = d.get("a")\ny = d.get("b") + d.get(k)\n'


def test_a_repeated_name_must_match_the_same_code():
    found = shape.find("a == a\na == b\n", "$x == $x")
    assert [item.binds for item in found] == [{"x": "a"}]


def test_a_statement_pattern_matches_statements():
    after, count = shape.rewrite("print(1)\nprint(2, 3)\n", "print($x)", "log($x)")
    assert count == 1 and after == "log(1)\nprint(2, 3)\n"


def test_columns_after_non_ascii_text_are_found_right():
    # The tree counts columns in bytes; a match after "é" must still be the match.
    source = 'q = "é"; d.get(z, None)\n'
    after, count = shape.rewrite(source, "d.get($k, None)", "d.get($k)")
    assert count == 1 and after == 'q = "é"; d.get(z)\n'


def test_crlf_line_ends_are_kept():
    after, _count = shape.rewrite("a = d.get(z, None)\r\nb = 1\r\n", "d.get($k, None)", "d.get($k)")
    assert after == "a = d.get(z)\r\nb = 1\r\n"


def test_an_outer_match_wins_over_one_inside_it():
    after, count = shape.rewrite("f(f(x))\n", "f($a)", "g($a)")
    assert count == 1 and after == "g(f(x))\n"


def test_a_pattern_that_is_not_python_is_refused():
    with pytest.raises(ValueError, match="not Python"):
        shape.check("def (", "x")


def test_a_rewrite_name_the_pattern_does_not_bind_is_refused():
    with pytest.raises(ValueError, match=r"\$zz"):
        shape.check("d.get($k, None)", "$zz")


def test_a_rewrite_that_breaks_the_code_is_refused():
    with pytest.raises(ValueError, match="does not parse"):
        shape.rewrite("x = f(1)\n", "f($a)", "f($a")


def test_nothing_matches_returns_the_source_unchanged():
    assert shape.rewrite("x = 1\n", "f($a)", "g($a)") == ("x = 1\n", 0)


async def test_a_dry_run_shows_the_change_and_writes_nothing(project):  # noqa: F811
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    agent, gateway, _events = make(
        project, call("rewrite_code", pattern="$d.get($k, None)", rewrite="$d.get($k)"), "Done."
    )
    report = await agent.run("rewrite it", model=MODEL)
    shown = gateway.results()[0]
    assert "-x = d.get(a, None)" in shown and "+x = d.get(a)" in shown
    assert "apply true" in shown
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == "x = d.get(a, None)\n"


async def test_apply_changes_every_matching_file_once_approved(project):  # noqa: F811
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    (project / "tests" / "test_cart.py").write_text("y = d.get(b, None)\n", encoding="utf-8")
    agent, _gateway, _events = make(
        project,
        call("rewrite_code", pattern="$d.get($k, None)", rewrite="$d.get($k)", apply=True),
        "Done.",
        answers=[YES, YES],
    )
    report = await agent.run("rewrite it", model=MODEL)
    assert sorted(report.changed) == ["cart.py", "tests/test_cart.py"]
    assert (project / "cart.py").read_text(encoding="utf-8") == "x = d.get(a)\n"


async def test_only_python_files_and_the_glob_are_searched(project):  # noqa: F811
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    (project / "notes.txt").write_text("d.get(a, None)\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("rewrite_code", pattern="$d.get($k, None)", rewrite="$d.get($k)", files="*.txt"),
        "Done.",
    )
    await agent.run("rewrite it", model=MODEL)
    assert "notes.txt" in gateway.results()[0] and "cart.py" not in gateway.results()[0]


async def test_a_file_whose_rewrite_breaks_it_is_left_out_and_said(project):  # noqa: F811
    (project / "cart.py").write_text("x = f(1)\n", encoding="utf-8")
    agent, gateway, _events = make(
        project, call("rewrite_code", pattern="f($a)", rewrite="f($a", apply=True), "Done."
    )
    report = await agent.run("rewrite it", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == "x = f(1)\n"
    assert "does not parse" in gateway.results()[0]


async def test_a_private_file_is_never_rewritten(project, tmp_path, monkeypatch):  # noqa: F811
    # The user's private_files names it; the rewrite must neither read nor change it.
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    (home / "anka.yaml").write_text("private_files:\n  - vault.py\n", encoding="utf-8")
    (project / "vault.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    agent, _gateway, _events = make(
        project,
        call(
            "rewrite_code",
            pattern="$d.get($k, None)",
            rewrite="$d.get($k)",
            files="*.py",
            apply=True,
        ),
        "Done.",
        answers=[YES],
    )
    report = await agent.run("rewrite it", model=MODEL)
    assert report.changed == ["cart.py"]
    assert (project / "vault.py").read_text(encoding="utf-8") == "x = d.get(a, None)\n"


async def test_a_bad_pattern_is_an_error_for_the_model(project):  # noqa: F811
    agent, gateway, _events = make(
        project, call("rewrite_code", pattern="def (", rewrite="x"), "Done."
    )
    await agent.run("rewrite it", model=MODEL)
    assert "not Python" in gateway.results()[0]


async def test_plan_mode_shows_but_never_writes(project):  # noqa: F811
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("rewrite_code", pattern="$d.get($k, None)", rewrite="$d.get($k)", apply=True),
        "Done.",
    )
    report = await agent.run("rewrite it", model=MODEL, mode="plan")
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == "x = d.get(a, None)\n"
    assert "plan mode" in gateway.results()[0]


async def test_a_file_whose_rewrite_breaks_it_does_not_stop_the_others(project):  # noqa: F811
    # The first file's rewrite puts code at the wrong indent; the second file takes it fine.
    (project / "cart.py").write_text("x = 1\n", encoding="utf-8")
    (project / "tests" / "test_cart.py").write_text("if t:\n    x = 1\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("rewrite_code", pattern="x = $v", rewrite="y = $v\n    z = 1", apply=True),
        "Done.",
        answers=[YES, YES],
    )
    report = await agent.run("rewrite it", model=MODEL)
    assert report.changed == ["tests/test_cart.py"]
    assert (project / "cart.py").read_text(encoding="utf-8") == "x = 1\n"
    assert "does not parse" in gateway.results()[0]


def test_the_tool_is_offered_only_when_the_request_asks_for_a_shape():
    assert "rewrite_code" in wanted_tools("rewrite every call of d.get", "write")
    assert "rewrite_code" in wanted_tools("yeniden yaz: tüm çağrılar", "write")
    assert "rewrite_code" not in wanted_tools("fix the total function", "write")


async def test_one_file_in_ask_mode_is_asked_with_its_own_diff(project):  # noqa: F811
    (project / "cart.py").write_text("x = d.get(a, None)\n", encoding="utf-8")
    agent, _gateway, events = make(
        project,
        call("rewrite_code", pattern="$d.get($k, None)", rewrite="$d.get($k)", apply=True),
        "Done.",
        answers=[YES],
    )
    report = await agent.run("rewrite", model=MODEL, mode="ask")
    assert report.changed == ["cart.py"]
    assert len(events.asked) == 1 and events.asked[0].change is not None
