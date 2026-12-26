# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What finished requests used, recorded and shown over time."""

import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.cli import language
from anka.cli.credentials import Credentials
from anka.cli.main import app
from anka.cli.ui.spending import cost_text, render_overview
from anka.execution.autonomous import AutonomousExecutor
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse, MeteredGateway, ledger
from anka.gateway.ledger import Spending, UsageEntry
from anka.models.adapters import openrouter
from anka.workspace import config_root
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401
from tests.unit.test_endpoints import server, settle  # noqa: F401


class Keys:
    def load_credentials(self):
        return Credentials(openrouter_api_key="k", anthropic_api_key="k")


def noon(days_ago=0):
    day = date.today() - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, 12).timestamp()


def entry(days_ago=0, model="m", project="/p", tokens=(100, 10), cost=0.5):
    return UsageEntry(noon(days_ago), project, model, *tokens, cost)


def lines():
    return [
        json.loads(line)
        for path in sorted((config_root() / "usage").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def shown(seen, width=100):
    console = Console(file=StringIO(), width=width, color_system=None)
    render_overview(console, seen)
    return console.file.getvalue()


# Recording ------------------------------------------------------------------


async def test_a_finished_request_is_recorded_without_its_content(server):  # noqa: F811
    gateway = AIGateway()
    gateway.project = "/work/shop"
    await gateway.execute_request(GatewayRequest(prompt="SECRET", model_name="mine/small"))
    (line,) = lines()
    assert abs(line.pop("time") - time.time()) < 60
    assert line == {
        "project": "/work/shop",
        "model": "mine/small",
        "input": 1_000_000,
        "output": 500_000,
        "cost_usd": 0.0,  # An own server without prices is free.
    }
    if os.name == "posix":
        (path,) = (config_root() / "usage").iterdir()
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


async def test_prices_of_an_own_server_are_recorded(server):  # noqa: F811
    text = (config_root() / "anka.yaml").read_text()
    settle(f"{text}    input_usd_per_million: 1\n    output_usd_per_million: 4\n")
    await AIGateway().execute_request(GatewayRequest(prompt="Hi", model_name="mine/small"))
    assert lines()[0]["cost_usd"] == pytest.approx(3.0)


@pytest.mark.parametrize(
    ("model", "usage", "cost"),
    [
        ("vendor/paid", {"prompt_tokens": 9, "completion_tokens": 9, "cost": 0.25}, 0.25),
        ("vendor/paid", {"prompt_tokens": 9, "completion_tokens": 9, "cost": 0}, 0.0),
        ("vendor/paid", {"prompt_tokens": 9, "completion_tokens": 9}, None),
        ("openrouter/free", {}, 0.0),
    ],
)
async def test_a_cost_nobody_named_is_not_zero(monkeypatch, model, usage, cost):
    async def post_json(*_args, **_kwargs):
        return {"choices": [{"message": {"content": "Hi"}}], "usage": usage}

    monkeypatch.setattr(openrouter, "post_json", post_json)
    await AIGateway(Keys()).execute_request(GatewayRequest(prompt="Hi", model_name=model), 1)
    assert lines()[0]["cost_usd"] == cost


async def test_missing_token_counts_make_the_cost_unknown(monkeypatch):
    from anka.models.adapters import anthropic

    async def post_json(*_args, **_kwargs):
        return {"content": [{"type": "text", "text": "Hi"}]}

    monkeypatch.setattr(anthropic, "post_json", post_json)
    request = GatewayRequest(prompt="Hi", model_name="claude-sonnet-5-6")
    await AIGateway(Keys()).execute_request(request, 1)
    assert lines()[0]["cost_usd"] is None


async def answer(request, _credentials):
    return GatewayResponse("Hi", request.model_name, 5, 1, 0.1)


async def test_failed_requests_are_not_recorded():
    async def fail(_request, _credentials):
        raise RuntimeError("broken")

    gateway = AIGateway(Keys())
    gateway._invoke_model_adapter = fail
    request = GatewayRequest(prompt="Hi", model_name="claude-sonnet-5-6", allow_fallbacks=False)
    with pytest.raises(RuntimeError):
        await gateway.execute_request(request, 1)
    assert not (config_root() / "usage").exists()


async def test_a_failed_write_never_breaks_a_request(monkeypatch):
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "usage").write_text("in the way")
    gateway = AIGateway(Keys())
    gateway._invoke_model_adapter = answer
    request = GatewayRequest(prompt="Hi", model_name="claude-sonnet-5-6")
    assert (await gateway.execute_request(request)).text == "Hi"
    assert ledger.overview(30).total.requests == 0


async def test_a_task_names_its_project_and_not_its_copy(tmp_path):
    gateway = AIGateway(Keys())
    gateway._invoke_model_adapter = answer
    metered = MeteredGateway(gateway)
    metered.project = "/work/shop"
    request = GatewayRequest(prompt="Hi", model_name="claude-sonnet-5-6")
    await metered.execute_request(request)
    assert lines()[0]["project"] == "/work/shop"
    assert request.project == ""

    # `anka issue` works in a checkout, but for the user's own folder.
    scripted = ScriptedGateway("An answer.")
    executor = AutonomousExecutor(
        tmp_path, Console(file=StringIO()), scripted, model_name="x", live=False
    )
    executor.project = Path("/work/other")
    await executor.execute_autonomous_task("Why?")
    assert {request.project for request in scripted.requests} == {str(Path("/work/other"))}


def test_several_processes_can_write_at_once():
    program = (
        "import sys, time\n"
        "from anka.gateway.ledger import UsageEntry, record\n"
        "for _ in range(200):\n"
        "    record(UsageEntry(time.time(), '/p', sys.argv[1] * 150, 1, 1, 0.01))\n"
    )
    writers = [subprocess.Popen([sys.executable, "-c", program, name]) for name in "abcd"]
    assert [writer.wait(60) for writer in writers] == [0, 0, 0, 0]
    seen = ledger.overview(2)
    assert seen.total.requests == len(lines()) == 800
    assert {spending.requests for spending in seen.models.values()} == {200}


def test_a_full_file_takes_no_more_and_says_so(monkeypatch):
    monkeypatch.setattr(ledger, "MAX_FILE_BYTES", 300)
    for _ in range(20):
        ledger.record(entry())
    seen = ledger.overview(2)
    assert 0 < seen.total.requests < 5
    assert seen.incomplete and "the real numbers are higher" in shown(seen)


def test_old_months_are_forgotten():
    folder = config_root() / "usage"
    folder.mkdir(parents=True)
    for name in ("2025-10.jsonl", "2025-11.jsonl", "2001-01.jsonl", "notes.txt"):
        (folder / name).write_text("")
    moment = datetime(2027, 1, 15, 12).timestamp()
    ledger.record(UsageEntry(moment, "/p", "m", 1, 1, 0.0))
    ledger.record(UsageEntry(moment, "/p", "m", 1, 1, 0.0))
    names = {path.name for path in folder.iterdir()}
    assert names == {"2025-11.jsonl", "2027-01.jsonl", "notes.txt"}


# Reading --------------------------------------------------------------------


def test_damaged_lines_are_skipped():
    ledger.record(entry())
    (path,) = (config_root() / "usage").iterdir()
    good = path.read_text().strip()
    bad = [
        b'{"time": 1',
        b"\xff\xfe",
        b"[]",
        b"7",
        b"{}",
        b"[" * 100_000,
        good.replace("100", "-100").encode(),
        good.replace("0.5", "NaN").encode(),
        good.replace("100", "1" + "0" * 400).encode(),
        good.replace("100", "null").encode(),
        b'{"time": 17',  # Cut off by a crash: the next request is not lost with it.
    ]
    with open(path, "ab") as handle:
        handle.write(b"\n" + b"\n".join(bad))
    ledger.record(entry())
    assert ledger.overview(1).total.requests == 2


def test_days_models_and_the_project_are_added_up(tmp_path):
    ledger.record(entry(0, "big", str(tmp_path), (1000, 100), 3.0))
    ledger.record(entry(2, "small", "/other", (10, 1), 1.0))
    ledger.record(entry(2, "small", "/other", (10, 1), None))
    ledger.record(entry(6, "local", "/other", (5000, 0), 0.0))
    ledger.record(entry(7, "too old"))
    seen = ledger.overview(7, tmp_path)
    today = date.today()
    assert [(today - day).days for day in seen.days] == [6, 2, 0]
    assert list(seen.models) == ["big", "small", "local"]
    assert (seen.total.requests, seen.total.tokens, seen.total.cost_usd) == (4, 6122, 4.0)
    assert (seen.project.requests, seen.project.cost_usd, seen.total.unpriced) == (1, 3.0, 1)


def test_an_unknown_cost_is_not_shown_as_zero():
    free, unknown, both = Spending(), Spending(), Spending()
    free.add(entry(cost=0.0))
    unknown.add(entry(cost=None))
    both.add(entry(cost=None))
    both.add(entry(cost=0.25))
    assert [cost_text(s) for s in (free, unknown, both)] == ["$0.0000", "–", "$0.2500+"]
    unknown.add(entry(cost=0.0))
    assert unknown.to_dict()["cost_usd"] is None


# Showing --------------------------------------------------------------------


@pytest.mark.parametrize("width", [34, 40, 60, 100])
def test_the_overview_fits_small_terminals(width):
    ledger.record(entry(0, "server/a-model-with-a-really-long-name:free", "/p", (12_345_678, 9)))
    ledger.record(entry(1, "\x1b[31mred", cost=None))
    text = shown(ledger.overview(30, Path("/p")), width)
    assert max(map(len, text.splitlines())) <= width
    assert "\x1b" not in text and "…" not in text
    for expected in ("12,345,687", "$0.5000", "$0.5000+", date.today().isoformat()):
        assert expected in text
    assert ("Requests" in text) == (width >= 50)


def test_the_command_prints_text_and_json(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = CliRunner().invoke
    assert "No requests were recorded" in run(app, ["usage"]).output
    ledger.record(entry(0, "big", str(Path.cwd().resolve()), cost=1.0))
    ledger.record(entry(3, "small", cost=3.0))

    text = run(app, ["usage"]).output
    assert "Last 30 days" in text and "25% of the cost" in text
    document = json.loads(run(app, ["usage", "--json"]).output)
    assert document["total"]["cost_usd"] == 4.0
    assert document["project"]["share_of_cost"] == 0.25
    assert [item["model"] for item in document["models"]] == ["small", "big"]
    assert len(document["days"]) == 2
    document = json.loads(run(app, ["usage", "--days", "1", "--json"]).output)
    assert document["total"]["requests"] == 1 and document["from"] == document["to"]
    assert run(app, ["usage", "--days", "0"]).exit_code != 0

    monkeypatch.setenv("ANKA_LANG", "tr")
    assert "Son 30 gün" in run(app, ["usage"]).output


def test_the_console_names_today_and_the_month(console_shell):  # noqa: F811
    assert console_shell.gateway.project == str(Path.cwd().resolve())
    ledger.record(entry(cost=0.25))
    text = console_shell.run("/usage")
    assert "today 110 tokens, $0.2500; this month 110 tokens, $0.2500" in text
    language.use("tr")
    assert "bugün 110 token, $0.2500; bu ay 110 token" in console_shell.run("/usage")
