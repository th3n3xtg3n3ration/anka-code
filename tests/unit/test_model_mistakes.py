# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the tools make of typical mistakes: one meaning is put right, a guess is refused."""

import errno
import json
import os
import subprocess
import time

import pytest

from anka import workspace_index
from anka.agent import AgentEvents, tools
from anka.agent.engine import _text_calls
from anka.agent.hooks import Hooks
from anka.agent.tools import MAX_RESULT_CHARS, Toolbox, TurnContext
from anka.conversation import tools as conversation_tools
from anka.execution import copies
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import commands_isolated
from anka.models.adapters.chat_format import tool_call
from anka.workspace_index import WorkspaceIndex
from tests.unit.test_agent import needs_commands

CART = (
    "class Cart:\n"
    "    def total(self, items):\n"
    "        for item in items:\n"
    "            result += item\n"
    "        return result\n"
    "\n"
    "    def count(self, items):\n"
    "        return len(items)\n"
)
LOOP = "        for item in items:\n            result += item\n"
NEW = "        for item in items:\n            result += item.price\n"
BETTER = CART.replace("+= item", "+= item.price")


@pytest.fixture
def shop(tmp_path):
    root = tmp_path / "project"
    (root / "shop").mkdir(parents=True)
    (root / "shop" / "cart.py").write_text(CART, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


async def use(root, name, arguments, box=None):
    box = box or Toolbox(root, AgentEvents())
    turn = TurnContext("auto", CheckpointStore(root, root.parent / "state").begin("test"))
    return await box.call(tool_call(name, arguments), turn)


async def edit(root, old, new, before=CART, **more):
    path = root / "shop" / "cart.py"
    path.write_bytes(before.encode())
    arguments = {"path": "shop/cart.py", "old_text": old, "new_text": new, **more}
    outcome = await use(root, "edit_file", arguments)
    return outcome, path.read_bytes().decode()


def numbered(text, first):
    return "\n".join(f"{n}: {line}" for n, line in enumerate(text.rstrip().split("\n"), first))


# Editing ----------------------------------------------------------------


async def test_an_edit_leaves_other_line_ends_alone(shop):
    mixed = CART.replace("\n", "\r\n", 3)
    _outcome, now = await edit(shop, LOOP, NEW, mixed)
    assert now == BETTER.replace("\n", "\r\n", 3)
    # New lines end like those next to them.
    _outcome, now = await edit(shop, "class Cart:\n", "class Cart:\n    size = 1\n", mixed)
    assert now == CART.replace("Cart:\n", "Cart:\n    size = 1\n").replace("\n", "\r\n", 4)
    _outcome, now = await edit(shop, "items", "goods", mixed, replace_all=True)
    assert now == CART.replace("items", "goods").replace("\n", "\r\n", 3)


async def test_crlf_in_the_texts_is_not_doubled(shop):
    crlf = [text.replace("\n", "\r\n") for text in (LOOP, NEW, CART, BETTER)]
    _outcome, now = await edit(shop, crlf[0], crlf[1], crlf[2])
    assert now == crlf[3]


async def test_a_rewritten_file_keeps_its_crlf(shop):
    path = shop / "shop" / "cart.py"
    path.write_bytes(CART.replace("\n", "\r\n").encode())
    box = Toolbox(shop, AgentEvents())
    await use(shop, "read_file", {"path": "shop/cart.py"}, box)
    outcome = await use(shop, "write_file", {"path": "shop/cart.py", "content": BETTER}, box)
    assert path.read_bytes().decode() == BETTER.replace("\n", "\r\n") and "CRLF" in outcome.content


async def test_copied_line_numbers_do_not_get_into_the_file(shop):
    assert (await edit(shop, numbered(LOOP, 3), numbered(NEW, 3)))[1] == BETTER
    assert (await edit(shop, numbered(LOOP, 3), NEW.rstrip()))[1] == BETTER
    # Only some lines have one, or others than in old_text: that may be text.
    for new in (numbered(NEW, 3) + "\nx = 1", numbered(NEW, 1)):
        outcome, now = await edit(shop, numbered(LOOP, 3), new)
        assert outcome.failed and "line numbers" in outcome.content and now == CART


def test_shifted_indentation_is_put_right():
    from anka.agent.edits import edited

    dedented = [text.replace("\n    ", "\n")[4:] for text in (LOOP, NEW)]
    assert edited(CART, *dedented) == BETTER
    tabs = CART.replace("    ", "\t")
    assert edited(tabs, LOOP, NEW) == BETTER.replace("    ", "\t")
    assert edited(CART, LOOP.replace("    ", "\t"), NEW.replace("    ", "\t")) == BETTER
    # A line that is deleted leaves no empty one behind.
    assert edited("a\nb \nc\n", "b\n", "") == "a\nc\n"


@pytest.mark.parametrize(
    "old, new",
    [
        # The lines have lost their relation to each other.
        ("for item in items:\nresult += item", "for item in items:\nresult += item.price"),
        # new_text is indented as in the file already; more would be too much.
        ("for item in items:\n    result += item", NEW),
        # One line of new_text lies further out than anything that was sent.
        (LOOP.replace("        ", "            "), "x = 1\n" + NEW),
    ],
)
async def test_unclear_indentation_is_refused_with_the_right_lines(shop, old, new):
    outcome, now = await edit(shop, old, new)
    assert outcome.failed and now == CART
    assert "3:         for item in items:\n4:             result += item" in outcome.content


async def test_errors_hold_what_the_next_try_needs(shop):
    outcome, _now = await edit(shop, CART.replace("return result", "return results"), BETTER)
    assert outcome.failed
    assert all(line in outcome.content for line in CART.splitlines())
    outcome, _now = await edit(shop, "items):", "items, tax):")
    assert "at lines 2, 7" in outcome.content
    # Whitespace aside, it is there twice.
    outcome, _now = await edit(shop, "x  \n", "y\n", "if a:\n    x\nelse:\n    x\n")
    assert outcome.failed and "occurs 2 times, at lines 2, 4" in outcome.content
    outcome, now = await edit(shop, "}\n}", "}", "}\n}\n}\n")
    assert outcome.failed and now == "}\n}\n}\n"


# Arguments --------------------------------------------------------------


async def test_false_as_text_is_false(shop):
    outcome, now = await edit(shop, "items)", "goods)", replace_all="false")
    assert outcome.failed and "occurs 3 times" in outcome.content and now == CART
    outcome, now = await edit(shop, "items)", "goods)", replace_all="maybe")
    assert "must be true or false" in outcome.content and now == CART


async def test_names_from_other_agents_are_understood(shop):
    arguments = {"file_path": "shop/cart.py", "old_string": LOOP, "new_string": NEW}
    assert not (await use(shop, "edit_file", arguments)).failed
    assert (shop / "shop" / "cart.py").read_text(encoding="utf-8") == BETTER
    found = await use(shop, "search", {"query": "def count", "path": "shop"})
    assert found.content.startswith("shop/cart.py:7:")
    part = await use(shop, "read_file", {"file": "shop/cart.py", "offset": 2, "limit": 2})
    assert part.content.startswith("2: ") and "3: " in part.content and "4: " not in part.content
    # Two candidates are a guess.
    outcome = await use(shop, "read_file", {"file": "a.py", "filename": "b.py"})
    assert "missing argument path; got file, filename" in outcome.content
    outcome = await use(shop, "write_file", {"path": "n.txt", "content": None})
    assert "missing argument content" in outcome.content and not (shop / "n.txt").exists()


async def test_no_command_runs_in_the_wrong_folder(shop):
    outcome = await use(shop, "run_command", {"command": "ls", "cwd": "shop"})
    assert outcome.failed and "cd" in outcome.content
    outcome = await use(shop, "list_files", {"depth": 2, "description": "look"})
    assert outcome.content.startswith("[Ignored, there is no argument depth]\n")


async def test_an_object_as_content_becomes_json_only_in_a_json_file(shop):
    data = {"name": "ş", "on": True}
    await use(shop, "write_file", {"path": "a.json", "content": data})
    assert json.loads((shop / "a.json").read_text(encoding="utf-8")) == data
    outcome = await use(shop, "write_file", {"path": "a.txt", "content": data})
    assert "must be a string" in outcome.content and not (shop / "a.txt").exists()


def test_json_with_one_meaning_is_read():
    wanted = {"path": "a.py", "content": "x\n"}
    text = json.dumps(wanted)
    for sent in (text.replace("\\n", "\n"), text + "}", json.dumps(text)):
        assert tool_call("write_file", sent)["arguments"] == wanted
    assert _text_calls('TOOL {"name": "a", "arguments": {"b": "1\n2"}}')[0]["arguments"] == {
        "b": "1\n2"
    }
    for sent in (text + text, text + " and more", "[1]"):
        call = tool_call("write_file", sent)
        assert call["error"] and call["arguments"] == {}


def test_a_json_error_says_what_to_do():
    assert "several steps" in tool_call("write_file", '{"content": "abc')["error"]
    assert "several steps" in tool_call("write_file", '{"content": "abc",')["error"]
    assert "backslash twice" in tool_call("search", '{"pattern": "\\d+"}')["error"]
    wrong = tool_call("search", '{"pattern": abc, "files": "*.py"}')["error"]
    assert "cut off" not in wrong and "abc" in wrong


# Reading and searching --------------------------------------------------


async def test_a_page_ends_before_it_would_have_a_gap(shop):
    lines = [f"{number:04} {'x' * 70}" for number in range(1, 601)]
    (shop / "long.txt").write_text("\n".join(lines), encoding="utf-8")
    seen, start = [], 1
    for _call in range(10):
        outcome = await use(shop, "read_file", {"path": "long.txt", "start": start})
        assert len(outcome.content) <= MAX_RESULT_CHARS and "left out" not in outcome.content
        *page, last = outcome.content.split("\n")
        if "continue with" not in last:
            seen += [*page, last]
            break
        seen += page
        start = int(last.rpartition("=")[2].rstrip("]"))
    assert seen == [f"{number}: {line}" for number, line in enumerate(lines, 1)]
    (shop / "one.js").write_text("a" * 50_000 + "\nlast", encoding="utf-8")
    outcome = await use(shop, "read_file", {"path": "one.js"})
    first, last = outcome.content.split("\n")
    assert first.endswith("characters more]") and last == "[1 more lines; continue with start=2]"
    # A line that fits is never cut.
    (shop / "prose.md").write_text("a" * 9_000 + "\n" + "b" * 9_000, encoding="utf-8")
    outcome = await use(shop, "read_file", {"path": "prose.md"})
    assert outcome.content.startswith(f"1: {'a' * 9_000}\n[1 more lines")


async def test_a_part_can_be_read_but_does_not_allow_replacing_the_whole(shop):
    box = Toolbox(shop, AgentEvents())
    part = await use(shop, "read_file", {"path": "shop/cart.py", "start": 2, "end": 3}, box)
    assert part.content.splitlines()[:2] == [
        "2:     def total(self, items):",
        "3:         for item in items:",
    ]
    assert "5 more lines; continue with start=4" in part.content
    write = {"path": "shop/cart.py", "content": "x = 1"}
    assert (await use(shop, "write_file", write, box)).failed
    await use(shop, "read_file", {"path": "shop/cart.py"}, box)
    assert not (await use(shop, "write_file", write, box)).failed
    outcome = await use(shop, "read_file", {"path": "shop/cart.py", "start": 99}, box)
    assert outcome.failed and "only 1 line" in outcome.content


async def test_a_path_that_lacks_folders_is_read_and_named(shop):
    for path in ("cart.py", "project/shop/cart.py"):
        outcome = await use(shop, "read_file", {"path": path})
        assert outcome.content.startswith(f"[{path} does not exist; this is shop/cart.py]\n1: ")
    # Nothing is changed or deleted under another name.
    assert (await use(shop, "delete_file", {"path": "cart.py"})).failed
    assert (
        await use(shop, "edit_file", {"path": "cart.py", "old_text": "1", "new_text": "2"})
    ).failed
    (shop / "cart").mkdir()
    (shop / "cart" / "cart.py").write_text("x = 1\n", encoding="utf-8")
    outcome = await use(shop, "read_file", {"path": "cart.py"})
    assert outcome.failed and "cart/cart.py, shop/cart.py" in outcome.content


async def test_hooks_see_the_corrected_path(shop):
    box = Toolbox(shop, AgentEvents())
    box.hooks = Hooks(before_tool={"read_file": "grep -q shop/cart.py && exit 2 || exit 0"})
    for arguments in ({"path": "cart.py"}, {"file_path": "shop/cart.py"}):
        outcome = await use(shop, "read_file", arguments, box)
        assert outcome.failed and "a hook of the user stopped this" in outcome.content


@pytest.mark.parametrize("git", [True, False])
@pytest.mark.parametrize(
    "pattern", ["def count", r"def\s+count", "def count(self, items)", "\bcount"]
)
async def test_search_finds_what_was_meant(shop, git, pattern):
    if not git:
        (shop / ".git").rename(shop.parent / "history")
    (shop / "top.js").write_text("nothing", encoding="utf-8")
    for files in ("", "shop", "shop/", "*.{js,py}", "*.js, *.py", "shop/**/*.py", "./shop/*.py"):
        outcome = await use(shop, "search", {"pattern": pattern, "files": files})
        assert outcome.content.startswith("shop/cart.py:7:"), files
    outcome = await use(shop, "search", {"pattern": pattern, "files": "*.rb"})
    assert outcome.content == "No matches: no file fits *.rb"
    outcome = await use(shop, "search", {"pattern": pattern, "files": "*.js"})
    assert outcome.content == "No matches"


# Large projects ---------------------------------------------------------


@pytest.mark.parametrize("git", [True, False])
async def test_nothing_is_missed_in_a_large_or_deep_project(tmp_path, git):
    root = tmp_path / "large"
    for number in range(2_100):
        folder = root / "src" / "main" / "java" / "shop" / f"part{number // 100:02}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"file{number}.py").write_text(f"def work_{number}():\n    pass\n", "utf-8")
    (root / "src" / "top.py").write_text("x = 1\n", encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    last = "src/main/java/shop/part20/file2099.py"
    found = await use(root, "search", {"pattern": r"\bwork_2099\b"})
    assert found.content.startswith(f"{last}:1:")
    assert last in (await use(root, "code_map", {"symbol": "work_2099"})).content
    assert (await use(root, "list_files", {})).content.startswith("2101 files.")
    listed = await use(root, "list_files", {"pattern": "src/**/*p.py"})
    assert listed.content == "src/top.py"  # "**/" may stand for no folder.
    if commands_isolated():
        box = Toolbox(root, AgentEvents())
        turn = TurnContext("auto", CheckpointStore(root, tmp_path / "state").begin("test"))
        command = {"command": f"echo '# x' >> {last}", "access": "write"}
        await box.call(tool_call("run_command", command), turn)
        assert turn.checkpoint.changed == [last]  # Or it could not be undone.
        box.close()


def test_a_limit_leaves_out_the_deepest_files_and_links_are_not_followed(tmp_path, monkeypatch):
    for path in ("b.txt", "a/a.txt", "a/b/c/d/e/deep.txt", "z/z.txt", "build/x.txt", ".x/y"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("x", encoding="utf-8")
    (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
    index = WorkspaceIndex(tmp_path)
    monkeypatch.setattr(index, "git_files", lambda: None)
    assert index.list_files() == ["b.txt", "a/a.txt", "a/b/c/d/e/deep.txt", "z/z.txt"]
    assert index.every_file() == index.list_files()
    monkeypatch.setattr("anka.workspace_index.MAX_INDEXED_FILES", 3)
    assert index.list_files() == ["b.txt", "a/a.txt", "z/z.txt"]
    monkeypatch.setattr("anka.workspace_index.MAX_INDEXED_FOLDERS", 1)
    assert index.list_files() == ["b.txt"]


async def test_text_that_begins_with_a_number_is_no_line_number(shop):
    ports = "port 80\n  8080: web\nweb\n"
    _outcome, now = await edit(shop, "8080: web ", "8080: api", ports)
    assert now == ports.replace("8080: web", "8080: api")


# Finding ----------------------------------------------------------------


async def test_a_search_never_leaves_the_project(tmp_path):
    root, other = tmp_path / "all" / "mine", tmp_path / "all" / "other"
    root.mkdir(parents=True)
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path / "all", check=True)
    for folder in (root, other):
        (folder / "x.py").write_text("password = 1\n", encoding="utf-8")
        (folder / ".env").write_text("password=secret\n", encoding="utf-8")
    for files in ("..", "../other", "*.py,../other/*", "{x.py,../other/.env}", str(other)):
        for name in ("search", "list_files"):
            outcome = await use(root, name, {"pattern": "password", "files": files, "path": files})
            assert "secret" not in outcome.content and "other/" not in outcome.content.split(": ")
    for files in ("", ".", ".env", str(root)):
        outcome = await use(root, "search", {"pattern": "password", "files": files})
        assert "secret" not in outcome.content


@pytest.mark.parametrize("folder", [".", "/", "./", "", "*", "ROOT"])
async def test_listing_the_whole_project_in_other_words(shop, folder):
    folder = str(shop) if folder == "ROOT" else folder
    for name in ("path", "pattern"):
        assert (await use(shop, "list_files", {name: folder})).content == "shop/cart.py"


async def test_folders_with_brackets_or_a_dot_and_several_braces_are_found(shop):
    for name in ("app/[id]/page.tsx", ".github/ci.yml", "shop/a.ts"):
        (shop / name).parent.mkdir(parents=True, exist_ok=True)
        (shop / name).write_text("needle = 1\n", encoding="utf-8")
    for files, found in (
        ("app/[id]", ["app/[id]/page.tsx"]),
        ("app/[id]/page.tsx", ["app/[id]/page.tsx"]),
        (".github", [".github/ci.yml"]),
        ("{app,shop}/**/*.{ts,tsx}", ["app/[id]/page.tsx", "shop/a.ts"]),
    ):
        for pattern in ("needle", r"\bneedle\b"):
            outcome = await use(shop, "search", {"pattern": pattern, "files": files})
            assert [line.split(":")[0] for line in outcome.content.splitlines()] == found
        outcome = await use(shop, "search", {"pattern": "absent", "files": files})
        assert outcome.content == "No matches"
    assert (await use(shop, "list_files", {"path": "app/[id]"})).content == "app/[id]/page.tsx"
    assert (await use(shop, "search", {"pattern": "x", "files": "{a,b}" * 9})).failed


# Undo -------------------------------------------------------------------


def stand_in(source, target):
    target.write_bytes(os.read(source, 100_000))


def no_clones(_source, _target):
    raise OSError(errno.EXDEV, "another disk")


@needs_commands
@pytest.mark.parametrize("git", [True, False])
@pytest.mark.parametrize(
    "command",
    [
        "echo hi",
        "rm a.txt",
        "echo more >> f.txt",
        "mv f.txt g.txt",
        "printf x > big.bin",
        "printf '' > .gitignore",
        "touch new.txt",
    ],
)
@pytest.mark.parametrize("clones", [True, False])
async def test_undo_never_deletes_what_was_there_before(
    tmp_path, monkeypatch, command, git, clones
):
    root = tmp_path / "project"
    root.mkdir()
    for name in "abcdef":
        (root / f"{name}.txt").write_text(name * 1000, encoding="utf-8")
    (root / "big.bin").write_bytes(b"x" * 9000)
    (root / "ignored.log").write_text("mine", encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        (root / ".gitignore").write_text("*.log\n", encoding="utf-8")
    monkeypatch.setattr(copies, "MAX_PACKED_BYTES", 3_500)
    for module in (copies, tools):
        monkeypatch.setattr(module, "MAX_READ_BYTES", 8_000)
    monkeypatch.setattr(copies, "clone", stand_in if clones else no_clones)
    if not git:
        monkeypatch.setattr(workspace_index, "MAX_INDEXED_FILES", 5)
        monkeypatch.setattr(conversation_tools, "MAX_INDEXED_FILES", 5)
        monkeypatch.setattr(tools, "MAX_INDEXED_FILES", 5)
    before = {path.name: path.read_bytes() for path in root.glob("*.*") if path.is_file()}
    before.setdefault(".gitignore", b"")
    time.sleep(0.05)
    store = CheckpointStore(root, tmp_path / "state")
    checkpoint = store.begin("test")
    box = Toolbox(root, AgentEvents())
    arguments = {"command": command, "access": "write"}
    outcome = await box.call(tool_call("run_command", arguments), TurnContext("auto", checkpoint))
    box.close()
    assert not outcome.failed
    contents = {path.read_bytes() for path in root.glob("*.*") if path.is_file()}
    changed = checkpoint.changed
    checkpoint.finish()
    if changed:
        store.undo()
    after = {path.name: path.read_bytes() for path in root.glob("*.*") if path.is_file()}
    # Whatever the command left is still there, unless everything came back.
    del before[".gitignore"]  # Hidden files are not covered.
    everything = clones and set(before.values()) <= set(after.values())
    assert everything or contents - {b""} <= set(after.values())
    assert everything or not (clones and git)
    assert after["a.txt"] == before["a.txt"] and after["ignored.log"] == b"mine"
    assert ("new.txt" in after) is (command == "touch new.txt" and not git)
