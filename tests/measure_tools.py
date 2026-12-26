# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the tools cost a model in steps, characters, and seconds. No model is asked.

Run it with ``python -m tests.measure_tools [project]``; pytest does not collect it.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from anka.agent import Agent, AgentEvents
from anka.agent.tools import TOOL_SPECS, Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from anka.models.adapters.chat_format import tool_call
from tests.scripted import MODEL, ScriptedGateway, call

REPOSITORY = Path(__file__).resolve().parents[1]
CART = (
    "class Cart:\n"
    "    def total(self, items):\n"
    "        result = 0\n"
    "        for item in items:\n"
    "            result += item\n"
    "        return result\n"
    "\n"
    "    def count(self, items):\n"
    "        return len(items)\n"
)
BETTER = CART.replace("result += item", "result += item.price")
LOOP = "        for item in items:\n            result += item\n"
LOOP_NOW = "        for item in items:\n            result += item.price\n"
HOLE = re.compile(r"^\[\.\.\. \d+ characters left out \.\.\.\]$", re.MULTILINE)
TABS = CART.replace("    ", "\t")
MIXED = CART.replace("\n", "\r\n", 3)


@dataclass
class Mistake:
    """One wrong call; ``wanted`` is the only right content of the file afterwards."""

    name: str
    tool: str
    arguments: Any
    wanted: Optional[str] = None
    # Without a change: what the answer must hold to be of use.
    needs: Tuple[str, ...] = ()
    # What an error must hold to make the second try right, if not the same.
    tells: Tuple[str, ...] = ()
    before: str = CART


def _edit(name: str, old: str, new: str, wanted: Optional[str] = BETTER, **more: Any) -> Mistake:
    extra = more.pop("extra", {})
    arguments = {"path": "shop/cart.py", "old_text": old, "new_text": new, **extra}
    return Mistake(name, "edit_file", arguments, wanted, **more)


def _dedent(text: str, size: int) -> str:
    return "\n".join(line[size:] for line in text.split("\n"))


def _numbered(text: str, first: int) -> str:
    lines = text.rstrip("\n").split("\n")
    return "\n".join(f"{number}: {line}" for number, line in enumerate(lines, first))


SENT = json.dumps({"path": "shop/cart.py", "old_text": LOOP, "new_text": LOOP_NOW})
MISTAKES = [
    _edit("edit without reading", LOOP, LOOP_NOW),
    _edit("trailing spaces", LOOP.replace(":\n", ":  \n"), LOOP_NOW),
    _edit("all indentation 4 too small", _dedent(LOOP, 4), _dedent(LOOP_NOW, 4)),
    _edit(
        "indentation lost in some lines",
        "for item in items:\nresult += item",
        "for item in items:\nresult += item.price",
        None,
        needs=("        for item in items:", "            result += item"),
    ),
    _edit("spaces, but the file has tabs", LOOP, LOOP_NOW, before=TABS, wanted=None),
    _edit("line numbers in old_text", _numbered(LOOP, 4), LOOP_NOW.rstrip("\n")),
    _edit("line numbers in both texts", _numbered(LOOP, 4), _numbered(LOOP_NOW, 4)),
    _edit(
        "one wrong word in ten lines",
        CART.replace("return result", "return results"),
        BETTER,
        None,
        needs=tuple(CART.rstrip().split("\n")),
    ),
    _edit("text that occurs twice", "items):", "items, tax):", None, needs=("2", "8")),
    _edit(
        "the edit was made before",
        LOOP,
        LOOP_NOW,
        None,
        needs=("            result += item.price",),
        before=BETTER,
    ),
    _edit(
        "CRLF in the texts, CRLF file",
        LOOP.replace("\n", "\r\n"),
        LOOP_NOW.replace("\n", "\r\n"),
        BETTER.replace("\n", "\r\n"),
        before=CART.replace("\n", "\r\n"),
    ),
    _edit("mixed line endings", LOOP, LOOP_NOW, None, before=MIXED),
    _edit(
        'replace_all as "false"',
        "items)",
        "items, 1)",
        None,
        needs=("2, 8, 9",),
        extra={"replace_all": "false"},
    ),
    Mistake(
        "names of another agent's tools",
        "edit_file",
        {"file_path": "shop/cart.py", "old_string": LOOP, "new_string": LOOP_NOW},
        BETTER,
        tells=("path, old_text, new_text",),
    ),
    Mistake(
        "query instead of pattern",
        "search",
        {"query": "def count"},
        needs=("cart.py:8",),
        tells=("pattern",),
    ),
    Mistake(
        "cmd instead of command",
        "run_command",
        {"cmd": "echo hello"},
        needs=("hello",),
        tells=("command",),
    ),
    Mistake(
        "raw line breaks in JSON",
        "edit_file",
        SENT.replace("\\n", "\n"),
        BETTER,
        tells=("control",),
    ),
    Mistake("a bracket too many in JSON", "edit_file", SENT + "}", BETTER, tells=("Extra data",)),
    Mistake(
        "JSON cut off by the output limit",
        "write_file",
        '{"path": "shop/cart.py", "content": "class Cart:\\n    def tot',
        needs=("several steps",),
    ),
    Mistake(
        "single backslash in JSON", "search", '{"pattern": "def \\w+\\("}', needs=("backslash",)
    ),
    Mistake(
        "half a path",
        "read_file",
        {"path": "cart.py"},
        needs=("6:         return result",),
        tells=("shop/cart.py",),
    ),
    Mistake(
        "project folder in the path",
        "read_file",
        {"path": "project/shop/cart.py"},
        needs=("6:         return result",),
        tells=("shop/cart.py",),
    ),
    Mistake("similar name", "read_file", {"path": "shop/carts.py"}, needs=("shop/cart.py",)),
    Mistake(
        "braces in a glob",
        "search",
        {"pattern": "def count", "files": "*.{py,js}"},
        needs=("cart.py:8",),
    ),
    Mistake(
        "a folder as the glob",
        "search",
        {"pattern": "def count", "files": "shop"},
        needs=("cart.py:8",),
    ),
    Mistake(
        "plain text with brackets",
        "search",
        {"pattern": "def count(self, items)"},
        needs=("cart.py:8",),
    ),
    Mistake(
        "\\b sent as a backspace",
        "search",
        {"pattern": "\bcount\b"},
        needs=("cart.py:8",),
    ),
    Mistake(
        "JSON content sent as an object",
        "write_file",
        {"path": "shop/data.json", "content": {"on": True}},
        needs=("Created shop/data.json",),
    ),
    Mistake(
        "a glob without files",
        "search",
        {"pattern": "def count", "files": "*.rb"},
        needs=("*.rb",),
    ),
]
# These have a right result that needs more than a constant.
SPECIAL = {
    "spaces, but the file has tabs": BETTER.replace("    ", "\t"),
    "mixed line endings": BETTER.replace("\n", "\r\n", 3),
}


def _turn(root: Path, state: Path) -> TurnContext:
    return TurnContext("auto", CheckpointStore(root, state).begin("measure"))


def _shop(folder: Path, text: str) -> Path:
    root = folder / "project"
    (root / "shop").mkdir(parents=True)
    (root / "shop" / "cart.py").write_bytes(text.encode())
    (root / "main.py").write_text("print('shop')\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


async def _after(mistake: Mistake) -> Tuple[str, int, str]:
    """Return what became of the call, the extra steps it costs, and the answer.

    A useful error costs the second try. After any other one the model has to look
    first. The same holds at least after a wrong change, if the model notices it.
    """
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        root = _shop(folder, mistake.before)
        box = Toolbox(root, AgentEvents())
        sent = tool_call(mistake.tool, mistake.arguments)
        outcome = await box.call(sent, _turn(root, folder / "state"))
        box.close()
        now = (root / "shop" / "cart.py").read_bytes().decode()
    wanted = SPECIAL.get(mistake.name, mistake.wanted)
    answer = outcome.content
    if "but: " in answer:  # The change broke the file.
        return "WRONG CHANGE", 2, answer
    if now != mistake.before:
        return ("right", 0, answer) if now == wanted else ("WRONG CHANGE", 2, answer)
    wants = (mistake.tells or mistake.needs) if outcome.failed else mistake.needs
    helped = bool(wants) and all(part in answer for part in wants)
    if not outcome.failed and helped:
        return "right", 0, answer
    if outcome.failed and helped:
        return "useful error", 1, answer
    return ("error" if outcome.failed else "SILENT MISS"), 2, answer


async def measure_mistakes(show: bool = False) -> None:
    print(f"\n{'Mistake':38}{'result':16}{'extra steps':>12}{'answer':>8}")
    total = 0
    for mistake in MISTAKES:
        result, steps, answer = await _after(mistake)
        total += steps
        print(f"{mistake.name:38}{result:16}{steps:12}{len(answer):8}")
        if show:
            print("    " + answer.replace("\n", "\n    "))
    print(f"{'Sum':38}{'':16}{total:12}")


async def _ask(box: Toolbox, root: Path, state: Path, name: str, **arguments: Any) -> Any:
    started = time.perf_counter()
    outcome = await box.call(tool_call(name, arguments), _turn(root, state))
    return outcome, time.perf_counter() - started


async def measure_reading(root: Path, state: Path) -> None:
    """Read every file to its end, and every function by its place in the code map."""
    box = Toolbox(root, AgentEvents())
    pages = holes = files = size = 0
    for relative in box._files():
        path = root / relative
        if path.suffix not in {".py", ".md", ".ts", ".toml", ".yml"}:
            continue
        files += 1
        count, seen, at = len(path.read_text(encoding="utf-8").splitlines()), set(), 1
        while at <= count:
            outcome, _time = await _ask(box, root, state, "read_file", path=relative, start=at)
            pages += 1
            size += len(outcome.content)
            holes += bool(HOLE.search(outcome.content))
            seen |= {int(n) for n in re.findall(r"^(\d+): ?", outcome.content, re.MULTILINE)}
            # A model that wants all goes on at the first line it has not seen.
            at = next((n for n in range(at, count + 1) if n not in seen), count + 1)
    print(f"\nAll {files} files read: {pages} calls, {holes} with a hole, {size} characters")
    can_end = (
        "end" in next(s for s in TOOL_SPECS if s["name"] == "read_file")["parameters"]["properties"]
    )
    whole, calls = 0, 0
    for relative in box._files("anka/agent/*.py"):
        box.code_map.outline(relative)
        for symbol in box.code_map._files[relative].symbols:
            if symbol.end - symbol.line < 5:
                continue
            until = {"end": symbol.end} if can_end else {}
            outcome, _time = await _ask(
                box, root, state, "read_file", path=relative, start=symbol.line, **until
            )
            whole, calls = whole + len(outcome.content), calls + 1
    print(f"One function read, from the code map: {whole // calls} characters ({calls} functions)")


def _large(root: Path, git: bool, count: int = 5_000) -> None:
    for number in range(count):
        area, part = divmod(number, 50)
        folder = root / "src" / "main" / "app" / "features" / f"area{area:03}"
        folder.mkdir(parents=True, exist_ok=True)
        near = f"from features.area{area:03}.part{(part + 1) % 50:02} import work_{number}\n"
        body = "\n\n".join(
            f"def {name}_{number}(value, limit=10):\n"
            f'    """Do step {name} of part {number}."""\n'
            f"    if value > limit:\n        return limit\n    return value + {number}\n"
            for name in ("work", "check", "store", "load", "clean")
        )
        (folder / f"part{part:02}.py").write_text(f"{near}\n\n{body}", encoding="utf-8")
    if git:
        for command in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", *command], cwd=root, check=True)


async def measure_large(git: bool) -> None:
    last = "src/main/app/features/area099/part49.py"
    checks: Dict[str, Tuple[str, Dict[str, Any], str]] = {
        "search, plain": ("search", {"pattern": "def work_4999"}, last),
        "search, \\b": ("search", {"pattern": r"\bwork_4999\b"}, last),
        "search, very common": ("search", {"pattern": "return limit"}, "more matches"),
        "code_map symbol, first": ("code_map", {"symbol": "work_4999"}, last),
        "code_map symbol, again": ("code_map", {"symbol": "check_4999"}, last),
        "code_map folder": ("code_map", {"path": "src"}, "def "),
        "list_files": ("list_files", {}, "5000 files"),
        "list_files, last folder": ("list_files", {"pattern": "*/area099/*"}, last),
        "read_file": ("read_file", {"path": last}, "return value"),
        "missing file": ("read_file", {"path": last.replace("part49", "part_49")}, last),
        "edit_file": (
            "edit_file",
            {"path": last, "old_text": "return value + 4999", "new_text": "return value"},
            "",
        ),
        "run_command read": ("run_command", {"command": "echo ok"}, "ok"),
        "run_command write": (
            "run_command",
            {"command": f"echo '# x' >> {last}", "access": "write"},
            "exit code 0",
        ),
    }
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        root = folder / "large"
        _large(root, git)
        box = Toolbox(root, AgentEvents())
        print(f"\n5,000 files, {'Git' if git else 'no Git'}")
        print(f"{'':28}{'characters':>10}{'seconds':>9}  complete")
        for title, (tool, arguments, wanted) in checks.items():
            if tool == "edit_file":
                arguments = {**arguments, "replace_all": True}
            turn = _turn(root, folder / "state")
            started = time.perf_counter()
            outcome = await box.call(tool_call(tool, arguments), turn)
            seconds = time.perf_counter() - started
            fine = wanted in outcome.content
            if tool == "run_command" and "write" in title:
                fine = fine and turn.checkpoint.changed == [last]
            answer = "yes" if fine else "NO"
            print(f"{title:28}{len(outcome.content):10}{seconds:9.3f}  {answer}")
        box.close()


async def measure_request(state: Path) -> None:
    """What every single request carries."""
    gateway = ScriptedGateway(call("list_files"), "Done.")
    agent = Agent(gateway, REPOSITORY, checkpoints=CheckpointStore(REPOSITORY, state))
    await agent.run("look", model=MODEL, mode="plan")
    sent = gateway.requests[0]
    print(
        f"\nEach request: {len(sent.system_prompt)} characters of instructions, "
        f"{len(json.dumps(sent.tools))} of tools"
    )


async def main() -> None:
    folders = [item for item in sys.argv[1:] if not item.startswith("--")]
    project = Path(folders[0]).resolve() if folders else REPOSITORY
    with tempfile.TemporaryDirectory() as name:
        os.environ["ANKA_CONFIG_DIR"] = name  # Never the user's own.
        state = Path(name) / "state"
        await measure_request(state)
        await measure_mistakes("--show" in sys.argv)
        await measure_reading(project, state)
        await measure_large(git=True)
        await measure_large(git=False)


if __name__ == "__main__":
    asyncio.run(main())
