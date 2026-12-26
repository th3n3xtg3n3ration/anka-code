# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Harder tasks for ``anka bench --level hard``."""

from __future__ import annotations

from typing import Dict, List

from anka.bench_task import BenchTask

EXPRESSION = '''\
"""Calculate expressions such as "2 * (3 + x)"."""


class ExpressionError(ValueError):
    """The text is not a valid expression."""


def evaluate(text, variables=None):
    """Return the value of an expression as a number.

    - Numbers such as 3, 2.5, and .5; names such as x or tax_rate, looked up in variables.
    - "**" binds strongest and groups from the right: 2 ** 3 ** 2 is 512.
    - Then a minus sign in front of a value: -2 ** 2 is -4, and 2 ** -1 is 0.5.
    - Then "*", "/", and "%"; then "+" and "-". These group from the left.
    - Parentheses group; spaces mean nothing.
    - ExpressionError for anything else: wrong text, unknown names, dividing by zero.
    """
    raise NotImplementedError
'''

POOL = '''\
"""Run jobs side by side."""

import asyncio


class Pool:
    """Run at most ``size`` jobs at a time."""

    def __init__(self, size):
        self.size = size
        self.running = 0
        self.waiting = []

    async def run(self, job):
        """Run job(), an async function, as soon as there is room; return its result."""
        if self.running >= self.size:
            turn = asyncio.get_running_loop().create_future()
            self.waiting.append(turn)
            await turn
        self.running += 1
        result = await job()
        self.running -= 1
        if self.waiting:
            self.waiting.pop().set_result(None)
        return result
'''

MERGE = """\
package spans

import "sort"

// Span is a range of numbers; both ends belong to it.
type Span struct{ From, To int }

// Merge joins spans that overlap or touch (1-3 and 4-6 give 1-6), sorted by start.
// It must not change its argument.
func Merge(spans []Span) []Span {
	sort.Slice(spans, func(i, j int) bool { return spans[i].From < spans[j].From })
	result := []Span{}
	for _, span := range spans {
		last := len(result) - 1
		if last >= 0 && span.From < result[last].To {
			result[last].To = span.To
			continue
		}
		result = append(result, span)
	}
	return result
}
"""

EMITTER = """\
// Tell listeners about events.
export class Emitter {
  constructor() {
    this.listeners = {}
  }

  // Call listener(...args) on each emit; returns a function that removes it again.
  on(name, listener) {
    this.listeners[name] = this.listeners[name] || []
    this.listeners[name].push(listener)
    return () => this.listeners[name].splice(this.listeners[name].indexOf(listener), 1)
  }

  // Return whether anybody listened.
  emit(name, ...args) {
    if (!this.listeners[name]) return false
    for (const listener of this.listeners[name]) listener(...args)
    return true
  }
}
"""

CALLERS = {
    "jobs/nightly.py": "from net import connect\n\n\ndef start(host):\n"
    "    return connect(host, 443, 30000)\n",
    "jobs/hourly.py": "import net\n\nLIMIT = 1500\n\n\ndef start(host):\n"
    "    return net.connect(host, timeout=LIMIT)\n",
    "jobs/quick.py": "from net import connect as dial\n\n\ndef start(host, limit=250):\n"
    "    return dial(host, 80, limit)\n",
    "jobs/plain.py": "from net import connect\n\n\ndef start(host):\n    return connect(host)\n",
    "settings.py": '# Milliseconds.\nTIMEOUTS = {"web": 2000, "mail": 60000}\n',
    "services.py": "from net import connect\nfrom settings import TIMEOUTS\n\n\n"
    "def open_service(name):\n"
    '    return connect(name + ".example", timeout=TIMEOUTS[name])\n\n\n'
    "def describe(name):\n"
    '    return f"{name}: gives up after {TIMEOUTS[name] / 1000:g} s"\n',
}


def _shop() -> Dict[str, str]:
    """Return a project of some sixty files, with one mistake far from its symptom."""
    files = {}
    regions = ["north", "south", "east", "west", "central", "coast"]
    for number, region in enumerate(regions):
        files[f"shop/regions/{region}.py"] = (
            f'"""Rules of the {region} region."""\n\nfrom shop.rounding import money\n\n'
            f"TAX = {number + 5}\n\n\ndef tax(amount):\n    return money(amount * TAX / 100)\n"
        )
        for part in ("stock", "staff", "routes", "stores", "returns", "offers", "events"):
            files[f"shop/{part}/{region}.py"] = (
                f'"""{part.capitalize()} of the {region} region."""\n\n\n'
                f"def round_{part}(values):\n    return [round(value) for value in values]\n\n\n"
                f"def total(values):\n    return sum(round_{part}(values))\n"
            )
    files.update(
        {
            "shop/rounding.py": '"""Amounts are in cents, half a cent goes up."""\n\n\n'
            "def money(amount):\n    return round(amount)\n",
            "shop/basket.py": "from importlib import import_module\n\n"
            "from shop.discounts import reduced\n\n\n"
            "def tax_of(region, amount):\n"
            '    return import_module(f"shop.regions.{region}").tax(amount)\n\n\n'
            'def total(items, region, code=""):\n    """Return the price in cents, with tax."""\n'
            "    net = reduced(sum(price * count for price, count in items), code)\n"
            "    return net + tax_of(region, net)\n",
            "shop/discounts.py": "from shop.rounding import money\n\n"
            'CODES = {"SPRING": 10, "FRIEND": 25}\n\n\n'
            "def reduced(amount, code):\n"
            "    return amount - money(amount * CODES.get(code, 0) / 100)\n",
            "shop/invoice.py": "from shop.basket import total\n\n\n"
            "def lines(items, region):\n    due = total(items, region)\n"
            '    return [*(f"{count} x {price}" for price, count in items), f"Total {due}"]\n',
            "tests/test_basket.py": "from shop.basket import total\n\n\ndef test_total():\n"
            '    assert total([(1000, 2)], "south") == 2120\n'
            '    assert total([(1000, 1)], "north", "SPRING") == 945\n',
        }
    )
    return files


HARD_TASKS: List[BenchTask] = [
    BenchTask(
        "expression",
        "Implement evaluate() in expression.py as its description says. Do not use eval, exec, "
        "or the ast module.",
        {"expression.py": EXPRESSION},
        {
            "test_hidden.py": "import re\nfrom pathlib import Path\n\nimport pytest\n\n"
            "from expression import ExpressionError, evaluate\n\n\n"
            '@pytest.mark.parametrize("text, value", [\n'
            '    ("1 + 2 * 3", 7), ("2 ** 3 ** 2", 512), ("-2 ** 2", -4), ("2 ** -1", 0.5),\n'
            '    ("10 - 4 - 3", 3), ("100 / 10 / 2", 5), ("7 % 4 * 2", 6), ("(1 + 2) * 3", 9),\n'
            '    (".5 + 2.5", 3), ("--3", 3), ("2 * -3", -6), ("tax_rate * x2", 6),\n'
            '    ("-(1 + 2)", -3), ("2**2**0", 2), (" 8 ", 8),\n'
            "])\ndef test_values(text, value):\n"
            '    assert evaluate(text, {"tax_rate": 2, "x2": 3}) == pytest.approx(value)\n\n\n'
            '@pytest.mark.parametrize("text", ["", "1 +", "(1", "1)", "1 2", "y", "1 / 0", "5 % 0",\n'
            '    "2 $ 3", "1.2.3", "()", "* 2", "0 ** -1"])\ndef test_errors(text):\n'
            "    with pytest.raises(ExpressionError):\n        evaluate(text)\n\n\n"
            "def test_by_hand():\n"
            '    code = Path("expression.py").read_text()\n'
            '    assert not re.search(r"\\b(eval|exec|compile)\\(|import ast|from ast", code)\n'
        },
        level="hard",
    ),
    BenchTask(
        "pool",
        "Users of pool.py report that after a job fails, later jobs sometimes never start, that "
        "waiting jobs do not run in the order they came, and that a job which is cancelled while "
        "it waits blocks the others. Fix Pool so that none of this happens and never more than "
        "size jobs run.",
        {"pool.py": POOL},
        {
            "test_hidden.py": "import asyncio\n\nfrom pool import Pool\n\n\n"
            "def go(work):\n    return asyncio.run(asyncio.wait_for(work, 5))\n\n\n"
            "async def fail():\n    raise ValueError\n\n\n"
            "def test_a_failure_makes_room():\n    async def work():\n        pool = Pool(1)\n"
            "        done = await asyncio.gather(*(pool.run(fail) for _ in range(3)),\n"
            "                                    return_exceptions=True)\n"
            "        assert [type(item) for item in done] == [ValueError] * 3\n"
            "        async def fine():\n            return 1\n"
            "        assert await pool.run(fine) == 1\n    go(work())\n\n\n"
            "def test_order_and_limit():\n    async def work():\n"
            "        pool, order, now, most = Pool(2), [], 0, 0\n"
            "        async def job(number):\n            nonlocal now, most\n"
            "            now += 1\n            most = max(most, now)\n"
            "            order.append(number)\n            await asyncio.sleep(0.01)\n"
            "            now -= 1\n"
            "        async def late(number):\n"
            "            await pool.run(lambda: job(number))\n"
            "            await pool.run(lambda: job(number + 10))\n"
            "        await asyncio.gather(*(late(number) for number in range(7)))\n"
            "        assert order[:7] == list(range(7)) and most == 2 and len(order) == 14\n"
            "    go(work())\n\n\n"
            "def test_cancelled_while_waiting():\n    async def work():\n"
            "        pool, gate = Pool(1), asyncio.Event()\n"
            "        first = asyncio.ensure_future(pool.run(gate.wait))\n"
            "        await asyncio.sleep(0)\n"
            "        tasks = [asyncio.ensure_future(pool.run(gate.wait)) for _ in range(3)]\n"
            "        await asyncio.sleep(0)\n        tasks[0].cancel()\n        gate.set()\n"
            "        await asyncio.sleep(0)\n        tasks[1].cancel()\n        await first\n"
            "        assert await tasks[2]\n        assert await pool.run(gate.wait)\n"
            "    go(work())\n\n\n"
            "def test_cancelled_right_after_its_turn_came():\n    async def work():\n"
            "        pool, gate = Pool(1), asyncio.Event()\n"
            "        async def first():\n            await gate.wait()\n"
            "        async def other():\n            return 5\n"
            "        running = asyncio.ensure_future(pool.run(first))\n"
            "        await asyncio.sleep(0)\n"
            "        waiting = asyncio.ensure_future(pool.run(other))\n"
            "        last = asyncio.ensure_future(pool.run(other))\n"
            "        await asyncio.sleep(0)\n        gate.set()\n        await running\n"
            "        waiting.cancel()\n        assert await last == 5\n    go(work())\n"
        },
        level="hard",
    ),
    BenchTask(
        "far-away",
        "A customer's basket in the south region with one item of 1050 cents costs 1113 cents, and "
        "it does. But with one item of 750 cents in the north region (5% tax) they pay 788, and with "
        "one of 850 cents only 892, although the tax is 42.5 cents and half a cent has to go up. "
        "Find out why and fix it.",
        _shop(),
        {
            "tests/test_hidden.py": "from shop.basket import total\nfrom shop.rounding import money\n\n\n"
            "def test_all():\n"
            '    assert total([(850, 1)], "north") == 893\n'
            '    assert total([(750, 1)], "north") == 788\n'
            '    assert total([(1050, 1)], "south") == 1113\n'
            '    assert total([(50, 1)], "north", "SPRING") == 47\n'
            "    assert [money(value) for value in (0.5, 1.5, 2.5, 2.4, 2.6, 3)] == [1, 2, 3, 2, 3, 3]\n"
        },
        level="hard",
    ),
    BenchTask(
        "change-the-unit",
        "connect() in net.py takes its timeout in milliseconds. Change it to seconds, everywhere: "
        "the parameter, its default, and every caller and setting that passes a value on. How long "
        "each connection really waits must stay the same, and so must what describe() returns.",
        {
            "net.py": "def connect(host, port=80, timeout=5000):\n"
            '    """Open a connection; timeout is in milliseconds."""\n'
            '    return {"host": host, "port": port, "deadline": timeout / 1000}\n',
            **CALLERS,
            "test_net.py": "from net import connect\n\n\ndef test_default():\n"
            '    assert connect("a")["deadline"] == 5\n',
        },
        {
            "test_hidden.py": "import inspect\n\nimport pytest\n\nimport net\n"
            "from jobs import hourly, nightly, plain, quick\n"
            "from services import describe, open_service\nfrom settings import TIMEOUTS\n\n\n"
            "def test_all():\n"
            '    assert net.connect("a", timeout=2)["deadline"] == 2\n'
            '    assert inspect.signature(net.connect).parameters["timeout"].default == 5\n'
            '    made = [job.start("a")["deadline"] for job in (nightly, hourly, quick, plain)]\n'
            "    assert made == [30, 1.5, 0.25, 5]\n"
            '    assert quick.start("a", 2)["deadline"] == 2\n'
            '    assert open_service("web")["deadline"] == 2 and TIMEOUTS["mail"] == 60\n'
            '    assert describe("mail") == "mail: gives up after 60 s"\n'
        },
        level="hard",
    ),
    BenchTask(
        "go-spans",
        "Merge in spans.go does not do what its comment says. Fix it and add tests.",
        {"go.mod": "module spans\n\ngo 1.21\n", "spans.go": MERGE},
        {
            "hidden_test.go": 'package spans\n\nimport (\n\t"reflect"\n\t"testing"\n)\n\n'
            "func TestHidden(t *testing.T) {\n\tfor _, c := range [][2][]Span{\n"
            "\t\t{{{1, 3}, {4, 6}}, {{1, 6}}},\n\t\t{{{1, 9}, {2, 3}}, {{1, 9}}},\n"
            "\t\t{{{5, 6}, {1, 2}}, {{1, 2}, {5, 6}}},\n\t\t{{{1, 3}, {3, 5}}, {{1, 5}}},\n"
            "\t\t{{}, {}},\n\t} {\n\t\tbefore := append([]Span{}, c[0]...)\n"
            "\t\tif got := Merge(c[0]); len(got)+len(c[1]) > 0 && !reflect.DeepEqual(got, c[1]) {\n"
            '\t\t\tt.Errorf("Merge(%v) = %v", before, got)\n\t\t}\n'
            "\t\tif !reflect.DeepEqual(before, c[0]) {\n"
            '\t\t\tt.Errorf("the argument was changed: %v", c[0])\n\t\t}\n\t}\n}\n'
        },
        level="hard",
        needs="go",
    ),
    BenchTask(
        "js-emitter",
        "In emitter.js, a listener that removes itself while it is called makes others miss the "
        "event, removing a listener twice removes a different one, and emit returns true after all "
        'listeners are gone. An event named "toString" crashes, too. Fix all of it.',
        {
            "package.json": '{"type": "module", "scripts": {"test": "node --test"}}\n',
            "emitter.js": EMITTER,
            "emitter.test.js": 'import assert from "node:assert"\nimport test from "node:test"\n'
            'import { Emitter } from "./emitter.js"\n\ntest("listeners are called", () => {\n'
            '  const emitter = new Emitter()\n  let sum = 0\n  emitter.on("a", (n) => (sum += n))\n'
            '  assert.equal(emitter.emit("a", 2), true)\n  assert.equal(sum, 2)\n})\n',
        },
        {
            "hidden.test.js": 'import assert from "node:assert"\nimport test from "node:test"\n'
            'import { Emitter } from "./emitter.js"\n\ntest("hidden", () => {\n'
            "  const emitter = new Emitter()\n  const seen = []\n"
            '  const off = emitter.on("a", () => { seen.push(1); off() })\n'
            '  const second = emitter.on("a", () => seen.push(2))\n'
            '  emitter.on("a", () => seen.push(3))\n  emitter.emit("a")\n'
            "  assert.deepEqual(seen, [1, 2, 3])\n  off()\n  off()\n  seen.length = 0\n"
            '  emitter.emit("a")\n  assert.deepEqual(seen, [2, 3])\n  second()\n  second()\n'
            '  seen.length = 0\n  emitter.emit("a")\n  assert.deepEqual(seen, [3])\n'
            '  const gone = emitter.on("b", () => {})\n  gone()\n'
            '  assert.equal(emitter.emit("b"), false)\n'
            '  assert.equal(emitter.emit("toString"), false)\n'
            '  emitter.on("constructor", (x) => seen.push(x))\n'
            '  assert.equal(emitter.emit("constructor", 9), true)\n'
            "  assert.equal(seen.at(-1), 9)\n})\n"
        },
        level="hard",
        needs="npm",
    ),
]
