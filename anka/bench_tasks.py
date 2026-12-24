"""Small tasks with checks that the model never sees, for ``anka bench``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class BenchTask:
    """One project, one request, and how to tell whether it was done well."""

    name: str
    request: str
    files: Dict[str, str]
    # Added after the work; they decide.
    hidden: Dict[str, str] = field(default_factory=dict)
    # Files that must stay as they are.
    keep: List[str] = field(default_factory=list)
    # Broken versions of a file, which the model's own tests have to notice.
    mutants: List[Dict[str, str]] = field(default_factory=list)


PAGES = '''\
"""Split results into pages."""


def page_count(total, size):
    return total // size


def page(items, number, size):
    """Return page ``number``; the first page is 1."""
    start = number * size
    return items[start : start + size]
'''

CONFIG = '''\
"""Read "name = value" lines."""


def parse(text):
    settings = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        name, value = line.split("=")
        settings[name.strip()] = value.strip()
    return settings
'''

SERVER = """\
from config import parse


def address(text):
    settings = parse(text)
    return f"{settings.get('host', 'localhost')}:{settings.get('port', '80')}"


def database(text):
    return parse(text).get("database_url")
"""

PRICES = """\
def calc(items, rate):
    net = sum(price * count for price, count in items)
    return round(net * (1 + rate), 2)
"""

HISTORY = '''\
class History:
    """Remember what was typed, newest last, without repeating the previous entry."""

    def __init__(self, entries=[], limit=100):
        self.entries = entries
        self.limit = limit

    def add(self, entry):
        if self.entries and self.entries[-1] == entry:
            return
        self.entries.append(entry)
        if len(self.entries) > self.limit:
            self.entries.pop()
'''

DURATION = '''\
import re


def seconds(text):
    """Turn "1h 30m", "45s", or "2m" into seconds. Anything else is a ValueError."""
    parts = re.findall(r"(\\d+)([hms])", text)
    if not parts or "".join(f"{n}{u}" for n, u in parts) != text.replace(" ", ""):
        raise ValueError(f"not a duration: {text!r}")
    return sum(int(number) * {"h": 3600, "m": 60, "s": 1}[unit] for number, unit in parts)
'''

TODO = '''\
"""A to-do list in a JSON file: todo.py add TEXT | list"""

import json
import sys
from pathlib import Path


def load(path):
    return json.loads(path.read_text()) if path.exists() else []


def main(arguments, path=Path("todo.json")):
    items = load(path)
    if arguments[:1] == ["add"] and len(arguments) == 2:
        items.append({"text": arguments[1], "done": False})
        path.write_text(json.dumps(items))
        return f"added {len(items)}"
    if arguments == ["list"]:
        return "\\n".join(f"{n}. {item['text']}" for n, item in enumerate(items, 1))
    raise SystemExit(__doc__)


if __name__ == "__main__":
    print(main(sys.argv[1:]))
'''

TASKS: List[BenchTask] = [
    BenchTask(
        "fix-pages",
        "Users say that the first page of results is missing and that the last, partly filled page "
        "is not counted. Fix pages.py.",
        {
            "pages.py": PAGES,
            "test_pages.py": "from pages import page_count\n\n\ndef test_full_pages():\n"
            "    assert page_count(20, 10) == 2\n",
        },
        {
            "test_hidden.py": "from pages import page, page_count\n\n\ndef test_all():\n"
            "    items = list(range(25))\n    assert page(items, 1, 10) == items[:10]\n"
            "    assert page(items, 3, 10) == items[20:]\n    assert page(items, 4, 10) == []\n"
            "    assert [page_count(n, 10) for n in (0, 1, 10, 11, 25)] == [0, 1, 1, 2, 3]\n"
        },
    ),
    BenchTask(
        "find-the-cause",
        "database() in server.py crashes when the URL holds a query such as "
        '"database_url = postgres://db/app?sslmode=require". Fix it.',
        {
            "config.py": CONFIG,
            "server.py": SERVER,
            "test_server.py": "from server import address\n\n\ndef test_address():\n"
            '    assert address("host = a\\nport = 1") == "a:1"\n',
        },
        {
            "test_hidden.py": "from config import parse\nfrom server import address, database\n\n\n"
            "def test_all():\n"
            '    assert database("database_url = p://d/a?x=1&y=2") == "p://d/a?x=1&y=2"\n'
            '    assert parse("token = a==") == {"token": "a=="}\n'
            '    assert address("motd = a=b\\nhost = h") == "h:80"\n'
        },
    ),
    BenchTask(
        "rename-everywhere",
        "Rename the function calc in prices.py to total_with_tax, everywhere in the project. "
        "Do not keep the old name. Behavior stays the same.",
        {
            "prices.py": PRICES,
            "invoice.py": "import prices\n\n\ndef line(items):\n"
            '    return f"Total: {prices.calc(items, 0.2):.2f}"\n',
            "report.py": "from prices import calc as compute\n\n\ndef report(orders):\n"
            "    return [compute(order, 0.2) for order in orders]\n",
            "plugins.py": 'import importlib\n\nHOOKS = {"price": "prices.calc"}\n\n\n'
            'def load(name):\n    module, function = HOOKS[name].split(".")\n'
            "    return getattr(importlib.import_module(module), function)\n",
            "test_prices.py": "from prices import calc\n\n\ndef test_calc():\n"
            "    assert calc([(10, 2)], 0.2) == 24.0\n",
        },
        {
            "test_hidden.py": "import prices\nfrom invoice import line\nfrom plugins import load\n"
            "from report import report\n\n\ndef test_all():\n"
            '    assert not hasattr(prices, "calc")\n'
            "    assert prices.total_with_tax([(10, 2)], 0.2) == 24.0\n"
            '    assert line([(10, 1)]) == "Total: 12.00"\n'
            "    assert report([[(10, 1)]]) == [12.0]\n"
            '    assert load("price") is prices.total_with_tax\n'
        },
    ),
    BenchTask(
        "two-bugs",
        "History in history.py mixes up the entries of different windows, and when it is full it "
        "forgets the entry just typed instead of the oldest one. Fix both.",
        {
            "history.py": HISTORY,
            "test_history.py": "from history import History\n\n\ndef test_no_repeats():\n"
            '    history = History([])\n    history.add("a")\n    history.add("a")\n'
            '    assert history.entries == ["a"]\n',
        },
        {
            "test_hidden.py": "from history import History\n\n\ndef test_all():\n"
            '    one, two = History(), History()\n    one.add("a")\n    assert two.entries == []\n'
            "    small = History(limit=2)\n"
            '    for entry in "abc":\n        small.add(entry)\n'
            '    assert small.entries == ["b", "c"]\n'
            '    assert History(["x"]).entries == ["x"]\n'
        },
    ),
    BenchTask(
        "write-tests",
        "Write thorough tests for duration.py in test_duration.py. Do not change duration.py.",
        {"duration.py": DURATION},
        keep=["duration.py"],
        mutants=[
            {"duration.py": DURATION.replace('"h": 3600', '"h": 360')},
            {"duration.py": DURATION.replace('"m": 60', '"m": 1')},
            {"duration.py": DURATION.replace("return sum(", "return max(")},
            {
                "duration.py": DURATION.replace(
                    'raise ValueError(f"not a duration: {text!r}")', "return 0"
                )
            },
        ],
    ),
    BenchTask(
        "add-a-command",
        'Add a command "done NUMBER" to todo.py. It marks an item as done and returns '
        '"done NUMBER". list then shows done items with " (done)" at the end. A number that does '
        'not exist ends the program with the message "no item NUMBER". Files written by the '
        "current version must keep working.",
        {
            "todo.py": TODO,
            "test_todo.py": "from todo import main\n\n\ndef test_add_and_list(tmp_path):\n"
            '    path = tmp_path / "t.json"\n    assert main(["add", "tea"], path) == "added 1"\n'
            '    assert main(["list"], path) == "1. tea"\n',
        },
        {
            "test_hidden.py": "import json\n\nimport pytest\n\nfrom todo import main\n\n\n"
            "def test_all(tmp_path):\n"
            '    path = tmp_path / "t.json"\n'
            '    path.write_text(json.dumps([{"text": t, "done": False} for t in "ab"]))\n'
            '    assert main(["done", "2"], path) == "done 2"\n'
            '    assert main(["list"], path) == "1. a\\n2. b (done)"\n'
            '    for wrong in ("0", "3", "-1"):\n'
            '        with pytest.raises(SystemExit, match=f"no item {wrong}"):\n'
            '            main(["done", wrong], path)\n'
        },
    ),
]
