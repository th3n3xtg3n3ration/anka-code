# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Examples written from the request, run on the old and the new code: what they show, and what not."""

import asyncio
import json
import shutil
import subprocess
import sys
import threading

import pytest

from anka.agent import examples
from anka.agent.examples import Failing, Report, examples_request
from anka.bench_hard_more import LOADER_START
from anka.bench_tasks import ALL_TASKS
from anka.execution.changes import FileChange
from anka.execution.isolation import CommandResult
from anka.execution.validation import WorkspaceValidator
from anka.gateway.router import FREE_MODEL
from tests.scripted import MODEL, call
from tests.unit.bench_hard_more_solutions import LOADER_SOLUTION
from tests.unit.test_agent import make, needs_commands, needs_sandbox
from tests.unit.test_bench import SOLUTIONS

BY_NAME = {task.name: task for task in ALL_TASKS}
NODE = shutil.which("node")
PRICES_REQUEST = "Prices below zero count as zero. Empty lists give zero."
OLD_CALC = "def total(prices):\n    return sum(prices)\n"
RIGHT_CALC = "def total(prices):\n    return sum(max(0, p) for p in prices)\n"
WRONG_CALC = "def total(prices):\n    return sum(max(0, p) for p in prices) if prices else 1\n"
PRICE_TEST = "from calc import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def change(root, name, after):
    path = root / name
    before = path.read_bytes() if path.exists() else None
    return FileChange(name, before, after.encode("utf-8"))


def answer(*items):
    """The model's answer: examples as the request asks for them, one JSON object."""
    return json.dumps({"examples": [{"quote": q, "code": c} for q, c in items]})


def scripted(text):
    async def ask(_system, _text):
        return text

    return ask


@pytest.fixture
def python(monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _m=("pytest",): sys.executable
    )


def price_examples():
    return answer(
        (
            "Prices below zero count as zero",
            "from calc import total\n\n\ndef test_anka_example_1():\n    assert total([-5]) == 0\n",
        ),
        (
            "Empty lists give zero",
            "from calc import total\n\n\ndef test_anka_example_2():\n    assert total([]) == 0\n",
        ),
    )


async def tried(root, changes, text, request=PRICES_REQUEST):
    validator = WorkspaceValidator(root, timeout_seconds=60)
    return await examples.check(validator, changes, request, scripted(text))


def prices_project(tmp_path, new=RIGHT_CALC):
    write(tmp_path, {"calc.py": OLD_CALC, "test_calc.py": PRICE_TEST})
    return [change(tmp_path, "calc.py", new)]


def test_a_question_or_a_test_only_change_is_not_examined(tmp_path):
    write(tmp_path, {"calc.py": OLD_CALC, "test_calc.py": PRICE_TEST})
    code = [change(tmp_path, "calc.py", RIGHT_CALC)]
    assert examples.applies(PRICES_REQUEST, code)
    assert not examples.applies("Do prices below zero count as zero?", code)
    assert not examples.applies(PRICES_REQUEST, [change(tmp_path, "test_calc.py", "x = 1\n")])
    assert not examples.applies("", code)
    assert not examples.applies(PRICES_REQUEST, [change(tmp_path, "notes.md", "# Notes\n")])


def test_a_change_of_more_than_400_lines_is_not_examined(tmp_path):
    big = "".join(f"x{n} = {n}\n" for n in range(401))
    assert not examples.applies(PRICES_REQUEST, [change(tmp_path, "calc.py", big)])
    assert examples.changed_lines([change(tmp_path, "calc.py", RIGHT_CALC)]) == 2


def test_the_free_chain_and_a_nearly_used_budget_skip_the_check():
    assert not examples.allowed(FREE_MODEL, 0.0, None)
    assert not examples.allowed("some-model", 0.9, 1.0)
    assert examples.allowed("some-model", 0.5, 1.0)
    assert examples.allowed("some-model", 0.0, None)


def test_a_quotation_must_be_in_the_request_spaces_and_capitals_aside():
    assert examples.quoted(PRICES_REQUEST, "prices  BELOW zero count as zero")
    assert not examples.quoted(PRICES_REQUEST, "The total is rounded to cents")
    assert not examples.quoted(PRICES_REQUEST, "   ")


def test_only_quoted_examples_with_their_test_are_kept():
    text = answer(
        ("Empty lists give zero", "def test_anka_example_1():\n    pass\n"),
        ("The total is rounded to cents", "def test_anka_example_2():\n    pass\n"),
        ("Prices below zero count as zero", "def other():\n    pass\n"),
    )
    kept = examples.parse(text, PRICES_REQUEST, "python")
    assert [(item.number, item.quote) for item in kept] == [(1, "Empty lists give zero")]


def test_an_answer_that_is_not_json_gives_nothing():
    assert examples.parse("VERDICT: OK", PRICES_REQUEST, "python") == []
    assert examples.parse('{"examples": "many"}', PRICES_REQUEST, "python") == []


def test_a_test_that_does_not_load_is_recognised_per_runner():
    assert examples.loaded("python", 1, "1 failed")
    assert not examples.loaded("python", 2, "ImportError while importing test module")
    assert not examples.loaded("go", 1, "FAIL pkg [build failed]")
    assert examples.loaded("go", 1, "--- FAIL: TestAnkaExample1")
    assert not examples.loaded("node", 1, "Error [ERR_MODULE_NOT_FOUND]")


def test_the_question_names_the_quote_the_test_and_what_it_got():
    text = examples_request([Failing("Empty lists give zero", "assert f([]) == 0", "got 1")])
    assert '"Empty lists give zero"' in text
    assert "assert f([]) == 0" in text and "got 1" in text
    assert "the request decides" in text
    assert "say why in one line" in text


def test_the_tried_notice_counts_in_words():
    assert examples.tried_notice(1) == "1 case from your request tried"
    assert examples.tried_notice(4) == "4 cases from your request tried"


@needs_sandbox
async def test_examples_that_pass_on_the_new_code_are_counted(tmp_path, python):
    changes = prices_project(tmp_path)
    before = sorted(path.name for path in tmp_path.iterdir())
    found = await tried(tmp_path, changes, price_examples())
    assert found == Report(tried=2, failing=[])
    assert sorted(path.name for path in tmp_path.iterdir()) == before  # Nothing is written here.
    assert not (tmp_path / "anka_examples").exists()


@needs_sandbox
async def test_an_example_that_fails_twice_on_the_new_code_is_told_once(tmp_path, python):
    changes = prices_project(tmp_path, new=WRONG_CALC)
    found = await tried(tmp_path, changes, price_examples())
    assert found.tried == 1
    assert [item.quote for item in found.failing] == ["Empty lists give zero"]
    assert "total([]) == 0" in found.failing[0].code
    assert "assert" in found.failing[0].output
    assert (tmp_path / "calc.py").read_text(encoding="utf-8") == OLD_CALC  # Not changed here.


@needs_sandbox
async def test_an_example_that_passes_the_second_time_is_dropped(tmp_path, python, monkeypatch):
    # The first run of the example fails for no reason of the code; the second one passes.
    real = examples.run_isolated
    calls = []

    def flaky_once(argv, *args, **kwargs):
        if any("anka_example" in part for part in argv) and not calls:
            calls.append(argv)
            return CommandResult(1, "a flaky failure", 0.0)
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(examples, "run_isolated", flaky_once)
    changes = prices_project(tmp_path)
    one = answer(
        (
            "Prices below zero count as zero",
            "from calc import total\n\n\ndef test_anka_example_1():\n    assert total([-5]) == 0\n",
        )
    )
    found = await tried(tmp_path, changes, one)
    assert calls and found.failing == [] and found.tried == 0


@needs_sandbox
async def test_an_example_that_does_not_load_on_either_code_is_dropped(tmp_path, python):
    broken = "from calc import nothing_here\n\n\ndef test_anka_example_1():\n    pass\n"
    found = await tried(
        tmp_path,
        prices_project(tmp_path),
        answer(("Empty lists give zero", broken)),
    )
    assert found == Report(tried=0, failing=[])


@needs_sandbox
async def test_an_example_that_only_loads_on_the_old_code_is_told(tmp_path, python):
    # The new code no longer has ``legacy``: the test loads on the old code, not on the new.
    write(tmp_path, {"calc.py": OLD_CALC + "\n\ndef legacy():\n    return 1\n"})
    write(tmp_path, {"test_calc.py": PRICE_TEST})
    changes = [change(tmp_path, "calc.py", RIGHT_CALC)]
    needs_old = (
        "from calc import total, legacy\n\n\ndef test_anka_example_1():\n    assert legacy() == 1\n"
    )
    found = await tried(tmp_path, changes, answer(("Empty lists give zero", needs_old)))
    assert [item.quote for item in found.failing] == ["Empty lists give zero"]


@needs_sandbox
async def test_a_model_that_fails_gives_no_examples(tmp_path):
    async def failing(_system, _text):
        raise RuntimeError("no answer")

    write(tmp_path, {"calc.py": OLD_CALC, "test_calc.py": PRICE_TEST})
    with pytest.raises(RuntimeError):
        await examples.check(
            WorkspaceValidator(tmp_path),
            [change(tmp_path, "calc.py", RIGHT_CALC)],
            PRICES_REQUEST,
            failing,
        )


@needs_sandbox
async def test_a_cancelled_check_stops_and_writes_nothing(tmp_path, python, monkeypatch):
    started = threading.Event()
    original = examples._examine

    def slow(*args, **kwargs):
        started.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(examples, "_examine", slow)
    changes = prices_project(tmp_path)
    task = asyncio.ensure_future(tried(tmp_path, changes, price_examples()))
    while not started.is_set():
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (tmp_path / "anka_examples").exists()


ENV_QUOTES = [
    "APP_DEBUG=false yazınca debug hâlâ açık kalıyor",
    "boş bırakılan bir değişken de programı çökertiyor",
    "Değişken, ayarın türünü korumalı",
    "boş bir değişken ayarlanmamış sayılmalı",
]
ENV_TESTS = [
    'path.write_text(\'{"debug": true}\')\n    assert load(path, {"APP_DEBUG": "false"})["debug"] is False\n',
    'path.write_text(\'{"retries": 3}\')\n    assert load(path, {"APP_RETRIES": ""})["retries"] == 3\n',
    'path.write_text(\'{"retries": 3}\')\n    assert load(path, {"APP_RETRIES": "5"})["retries"] == 5\n',
    'path.write_text(\'{"name": "shop"}\')\n    assert load(path, {"APP_NAME": ""})["name"] == "shop"\n',
]
# The first fix only: a yes or no is read, but an empty variable still crashes or is taken as text.
WRONG_LOADER = LOADER_START.replace(
    "        return bool(text)", '        return text.strip().lower() in {"true", "yes", "on", "1"}'
)


def env_examples():
    return answer(
        *[
            (
                quote,
                "from appconf.loader import load\n\n\ndef test_anka_example_"
                f"{number}(tmp_path):\n    path = tmp_path / 'settings.json'\n    {body}",
            )
            for number, (quote, body) in enumerate(zip(ENV_QUOTES, ENV_TESTS), start=1)
        ]
    )


def env_project(tmp_path, loader):
    task = BY_NAME["env-settings"]
    write(tmp_path, {**task.files, "pyproject.toml": "[project]\nname = 'app'\n"})
    write(tmp_path, {"appconf/loader.py": loader})
    return [change(tmp_path, "appconf/loader.py", loader)]


@needs_sandbox
async def test_the_settings_task_right_code_passes_all_four_statements(tmp_path, python):
    changes = env_project(tmp_path, LOADER_SOLUTION)
    found = await examples.check(
        WorkspaceValidator(tmp_path, timeout_seconds=60),
        changes,
        BY_NAME["env-settings"].request,
        scripted(env_examples()),
    )
    assert found == Report(tried=4, failing=[])


@needs_sandbox
async def test_the_settings_task_wrong_code_is_told_about_the_empty_variables_once(
    tmp_path, python
):
    changes = env_project(tmp_path, WRONG_LOADER)
    asked = []

    async def ask(system, text):
        asked.append(text)
        return env_examples()

    found = await examples.check(
        WorkspaceValidator(tmp_path, timeout_seconds=60),
        changes,
        BY_NAME["env-settings"].request,
        ask,
    )
    assert len(asked) == 1  # One question to the model for the examples, and no more.
    assert found.tried == 2
    assert [item.quote for item in found.failing] == [ENV_QUOTES[1], ENV_QUOTES[3]]
    text = examples_request(found.failing)
    assert ENV_QUOTES[1] in text and ENV_QUOTES[3] in text
    assert (tmp_path / "appconf" / "loader.py").read_text(encoding="utf-8") == WRONG_LOADER


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@needs_commands
async def test_the_emitter_task_right_code_passes_and_the_wrong_one_is_told_about_toString(
    tmp_path, python
):
    task = BY_NAME["js-emitter"]
    write(tmp_path, dict(task.files))
    changes = [change(tmp_path, "emitter.js", SOLUTIONS["js-emitter"]["emitter.js"])]
    found = await examples.check(
        WorkspaceValidator(tmp_path, timeout_seconds=60),
        changes,
        task.request,
        scripted(emitter_examples()),
    )
    assert found == Report(tried=4, failing=[])

    wrong = [change(tmp_path, "emitter.js", WRONG_EMITTER)]
    found = await examples.check(
        WorkspaceValidator(tmp_path, timeout_seconds=60),
        wrong,
        task.request,
        scripted(emitter_examples()),
    )
    assert found.tried == 3
    assert [item.quote for item in found.failing] == [EMITTER_QUOTES[3]]


EMITTER_QUOTES = [
    "a listener that removes itself while it is called makes others miss the event",
    "removing a listener twice removes a different one",
    "emit returns true after all listeners are gone",
    'An event named "toString" crashes, too',
]
EMITTER_TESTS = [
    'import assert from "node:assert"\nimport test from "node:test"\n'
    'import { Emitter } from "../emitter.js"\n\n'
    'test("the next listener still runs", () => {\n'
    "  const emitter = new Emitter()\n  const seen = []\n"
    '  const off = emitter.on("a", () => { seen.push(1); off() })\n'
    '  emitter.on("a", () => seen.push(2))\n  emitter.emit("a")\n'
    "  assert.deepEqual(seen, [1, 2])\n})\n",
    'import assert from "node:assert"\nimport test from "node:test"\n'
    'import { Emitter } from "../emitter.js"\n\n'
    'test("the other listener stays", () => {\n'
    "  const emitter = new Emitter()\n  const seen = []\n"
    '  const first = emitter.on("a", () => seen.push(1))\n'
    '  emitter.on("a", () => seen.push(2))\n  first()\n  first()\n  emitter.emit("a")\n'
    "  assert.deepEqual(seen, [2])\n})\n",
    'import assert from "node:assert"\nimport test from "node:test"\n'
    'import { Emitter } from "../emitter.js"\n\n'
    'test("empty after all are gone", () => {\n'
    '  const emitter = new Emitter()\n  const off = emitter.on("a", () => {})\n  off()\n'
    '  assert.equal(emitter.emit("a"), false)\n})\n',
    'import assert from "node:assert"\nimport test from "node:test"\n'
    'import { Emitter } from "../emitter.js"\n\n'
    'test("toString is an event name", () => {\n'
    "  const emitter = new Emitter()\n  const seen = []\n"
    '  emitter.on("toString", () => seen.push(1))\n'
    '  assert.equal(emitter.emit("toString"), true)\n  assert.deepEqual(seen, [1])\n})\n',
]

WRONG_EMITTER = """\
// Tell listeners about events.
export class Emitter {
  constructor() {
    this.listeners = {}
  }

  on(name, listener) {
    const own = { listener }
    this.listeners[name] = this.listeners[name] || []
    this.listeners[name].push(own)
    return () => { this.listeners[name] = this.listeners[name].filter((x) => x !== own) }
  }

  emit(name, ...args) {
    const all = this.listeners[name] || []
    if (!all.length) return false
    for (const own of [...all]) own.listener(...args)
    return true
  }
}
"""


def emitter_examples():
    return answer(*zip(EMITTER_QUOTES, EMITTER_TESTS))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


CART_REQUEST = "Totals of empty lists are zero."
CART_EXAMPLE = answer(
    (
        "Totals of empty lists are zero",
        "from cart import total\n\n\ndef test_anka_example_1():\n    assert total([]) == 0\n",
    )
)


def cart_project(project, new):
    (project / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    edit = call("edit_file", path="cart.py", old_text="return 0", new_text=new)
    return edit


def model(request):
    """The examples question gets the examples; every other request gets a plain reply."""
    return CART_EXAMPLE if request.system_prompt == examples.SYSTEM else "Done."


@needs_sandbox
async def test_the_agent_is_told_once_what_the_examples_show(project):
    edit = cart_project(project, "return sum(items) or 1")
    agent, gateway, _events = make(
        project, edit, "Done.", *[model] * 6, validate=True, examples=True
    )
    await agent.run(CART_REQUEST, model=MODEL, mode="auto")
    asked = [item for item in gateway.requests if item.system_prompt == examples.SYSTEM]
    told = [
        item
        for item in gateway.requests
        if item.messages and "fail on your new code" in item.messages[-1].content
    ]
    assert len(asked) == 1
    assert len(told) == 1
    assert '"Totals of empty lists are zero"' in told[0].messages[-1].content
    assert (project / "cart.py").read_text(
        encoding="utf-8"
    ) == "def total(items):\n    return sum(items) or 1\n"


@needs_sandbox
async def test_examples_can_be_turned_off(project):
    edit = cart_project(project, "return sum(items)")
    agent, gateway, _events = make(
        project, edit, "Done.", *[model] * 3, validate=True, examples=False
    )
    await agent.run(CART_REQUEST, model=MODEL, mode="auto")
    assert not [item for item in gateway.requests if item.system_prompt == examples.SYSTEM]


def test_only_the_users_file_can_switch_the_examples_off(tmp_path, monkeypatch):
    from anka.cli.config.manager import ConfigManager

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text("validation:\n  examples: false\n", encoding="utf-8")
    assert ConfigManager(workspace_path=project).load_config().validation.examples is False
    (home / "anka.yaml").write_text("validation:\n  examples: true\n", encoding="utf-8")
    assert ConfigManager(workspace_path=project).load_config().validation.examples is True


@needs_sandbox
async def test_an_unattended_task_is_told_once_what_the_examples_show(tmp_path, monkeypatch):
    from tests.unit import test_unattended as unattended

    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "test_calc.py").write_text(
        "from calc import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )

    calc_example = CART_EXAMPLE.replace("from cart import", "from calc import")

    def dispatch(request):
        return calc_example if request.system_prompt == examples.SYSTEM else "Done."

    executor, gateway = unattended.make(
        root,
        unattended.edit("return 0", "return sum(items) or 1", path="calc.py"),
        "Done.",
        *[dispatch] * 6,
    )
    executor.examples = True  # Read from the user's file in the real run.
    await executor.execute_autonomous_task(CART_REQUEST, "Autonomous")
    asked = [item for item in gateway.requests if item.system_prompt == examples.SYSTEM]
    told = [
        item
        for item in gateway.requests
        if item.messages and "fail on your new code" in item.messages[-1].content
    ]
    assert len(asked) == 1 and len(told) == 1


@needs_sandbox
async def test_a_wrong_example_for_right_code_is_told_and_the_code_stays(tmp_path, python):
    # The example expects True for a yes or no that the settings read as False: the example is wrong.
    wrong_example = answer(
        (
            "APP_DEBUG=false yazınca debug hâlâ açık kalıyor",
            "from appconf.loader import load\n\n\ndef test_anka_example_1(tmp_path):\n"
            "    path = tmp_path / 'settings.json'\n"
            "    path.write_text('{\"debug\": true}')\n"
            '    assert load(path, {"APP_DEBUG": "false"})["debug"] is True\n',
        )
    )
    changes = env_project(tmp_path, LOADER_SOLUTION)
    found = await examples.check(
        WorkspaceValidator(tmp_path, timeout_seconds=60),
        changes,
        BY_NAME["env-settings"].request,
        scripted(wrong_example),
    )
    assert [item.quote for item in found.failing] == [ENV_QUOTES[0]]
    assert (tmp_path / "appconf" / "loader.py").read_text(encoding="utf-8") == LOADER_SOLUTION
