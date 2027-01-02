# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Finding definitions and uses, and agents the user describes."""

import asyncio

import pytest

from anka.agent.specialists import find_specialists
from anka.agent.symbols import CodeMap, symbols_of
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox, project  # noqa: F401
from tests.unit.test_research import ByConversation

SOURCES = {
    "a.py": ("class A(B):\n    @x\n    async def go(self,\n        b=1):\n        pass\nMAX = 3\n",)
    + ([("A", 0), ("go", 1), ("MAX", 0)],),
    "a.ts": (
        "export class A<T> extends B {\n  private async load(id: string): Promise<void> {\n"
        "    if (x) {\n    }\n    return foo(a => {\n    })\n  }\n}\n"
        "export const add = (a: number) => a\ntype X = string\n",
        [("A", 0), ("load", 1), ("add", 0), ("X", 0)],
    ),
    "a.go": (
        "func (s *Server) Run(a int) error {\n}\ntype Server struct {\n}\n",
        [("Run", 0), ("Server", 0)],
    ),
    "a.rs": (
        "pub(crate) async fn go() {\n}\nimpl Show for X {\n    pub fn new() -> Self {\n    }\n}\n",
        [("go", 0), ("X", 0), ("new", 1)],
    ),
    "A.java": (
        "public class A {\n    private final int x = 3;\n    static <T> List<T> of(T a) {\n"
        "        return new Foo(a, {\n        else if (a) {\n    }\n}\n",
        [("A", 0), ("of", 1)],
    ),
    "a.c": ("static int add(int a)\n{\n  return add(a);\n}\n", [("add", 0)]),
    "a.rb": ("class A\n  def self.go!(x)\n  end\nend\n", [("A", 0), ("go!", 1)]),
    "a.txt": ("def a(): pass", []),
}


@pytest.mark.parametrize("name", SOURCES)
def test_definitions_are_found(name):
    text, expected = SOURCES[name]
    assert [(item.name, item.depth) for item in symbols_of(name, text)] == expected


def test_uses_name_the_function_around_them(tmp_path):
    (tmp_path / "a.py").write_text("def total(x):\n    return x\n\ntotals = 1\n")
    (tmp_path / "test_a.py").write_text("from a import total\n")
    (tmp_path / "b.py").write_text("import a\n\nclass B:\n    def go(self):\n        a.total(1)\n")
    code = CodeMap(tmp_path)
    files = ["a.py", "test_a.py", "b.py", "gone.py"]
    defined, uses = code.find("a.total()", files)
    assert defined == ["a.py:1-2: def total(x)"]
    assert uses == ["b.py:5 (in go): a.total(1)", "test_a.py:1: from a import total"]
    assert code.similar("TOT") == ["total", "totals"]
    # The map follows changes.
    (tmp_path / "a.py").write_text("\n\ndef total(x, y):\n    return x\n")
    assert code.find("total", files)[0] == ["a.py:3-4: def total(x, y)"]
    assert code.overview("", files)[:2] == ["a.py", "  3: def total(x, y)  [2 files]"]
    assert code.overview("nothing", files) == []


async def test_the_model_asks_the_map(project):  # noqa: F811
    (project / ".env").write_text("total=1")
    agent, gateway, _events = make(
        project,
        [
            call("code_map", symbol="total"),
            call("code_map", path="cart.py"),
            call("code_map"),
            call("code_map", path=".env"),
            call("code_map", symbol="totl"),
            call("code_map", path="../x"),
            call("code_map", about="add up the cart"),
        ],
        "Done.",
    )
    agent.toolbox._embedding = ()  # No local model in a test: words are compared.
    await agent.run("go", model=MODEL)
    symbol, outline, overview, secret, unknown, outside, about = gateway.results()
    assert "(by words;" in about and "cart.py:1: def total" in about
    assert "Defined:\ncart.py:1" in symbol and "tests/test_cart.py" in symbol
    assert ".env" not in symbol
    assert outline.startswith("1: def total") and "cart.py" in overview
    assert "secrets" in secret and "not in the code" in unknown and "Error" in outside


AUDITOR = (
    "---\nname: Auditor\ndescription: Finds\n  security holes\nmodel: x/paid\n---\nTrust nobody.\n"
)


async def test_an_own_agent_works_with_its_instructions_and_cannot_change_anything(
    project,  # noqa: F811
):
    folder = project / ".claude" / "agents"
    folder.mkdir(parents=True)
    (folder / "auditor.md").write_text(AUDITOR)
    (folder / "broken.md").write_text("---\nname: broken\n---\n")

    async def helper(first, count):
        if count == 1:
            assert "Look at cart.py" in first
            return [
                call("write_file", path="x.py", content="1"),
                call("run_command", command="echo hi > x.py", access="write"),
            ]
        return "One hole."

    agent, _gateway, _events = make(project)
    ask = call("ask_agent", agent="auditor", task="Look at cart.py")
    agent.gateway = gateway = ByConversation(ask, "Done.", helper=helper)
    await agent.run("check it", model=MODEL)
    assert gateway.results() == ["One hole."]
    [first, second] = gateway.helpers
    assert "Trust nobody." in first.system_prompt
    assert first.model_name == MODEL  # A project does not choose what is paid for.
    refused = [item.content for item in second.messages if "Error" in item.content]
    assert len(refused) == 2 and not (project / "x.py").exists()
    spec = next(item for item in gateway.requests[0].tools if item["name"] == "ask_agent")
    assert "auditor: Finds security holes" in spec["description"]
    assert "broken" not in spec["description"]


async def test_agents_asked_together_work_together(project):  # noqa: F811
    (project / ".anka" / "agents").mkdir(parents=True)
    (project / ".anka" / "agents" / "a.md").write_text(AUDITOR)
    both, waiting = asyncio.Event(), []

    async def helper(first, count):
        waiting.append(first)
        if len(waiting) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 5)
        return "One." if "first" in first else "Two."

    agent, _gateway, _events = make(project)
    asks = [call("ask_agent", agent="auditor", task=task) for task in ("first", "second")]
    agent.gateway = gateway = ByConversation(asks, "Done.", helper=helper)
    await agent.run("check it", model=MODEL)
    assert gateway.results() == ["One.", "Two."]


async def test_an_edit_shows_who_uses_what_changed(project):  # noqa: F811
    (project / "cart.py").write_text("def total(items):\n    return 0\n\nLIMIT = 5\n")
    (project / "app.py").write_text("import cart\n\ndef go():\n    return cart.total([1])\n")
    gateway_calls = [
        call("read_file", path="cart.py"),
        call("edit_file", path="cart.py", old_text="return 0", new_text="return 1"),
        call("edit_file", path="cart.py", old_text="(items)", new_text="(items, tax)"),
        call("edit_file", path="cart.py", old_text="LIMIT = 5", new_text="LIMIT = 6"),
        call("edit_file", path="cart.py", old_text="total", new_text="sum_up"),
    ]
    agent, gateway, _events = make(project, gateway_calls, "Done.")
    await agent.run("go", model=MODEL, mode="auto")
    _read, inside, signature, constant, renamed = gateway.results()
    assert "is used here" not in inside  # Only the inside changed.
    assert "total is used here:\napp.py:4 (in go): return cart.total([1])" in signature
    assert "is used here" not in constant  # Nobody uses it.
    assert "is used here" not in renamed  # The same places were shown before.


def test_a_personal_agent_may_name_its_model(project, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config" / "agents").mkdir(parents=True)
    (tmp_path / "config" / "agents" / "a.md").write_text(AUDITOR)
    assert find_specialists(project)["auditor"].model == "x/paid"


async def test_without_agents_the_tool_does_not_exist(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    agent.gateway = gateway = ScriptedGateway("Hi.")
    await agent.run("hi", model=MODEL)
    assert "ask_agent" not in {item["name"] for item in gateway.requests[0].tools}


@needs_commands
async def test_an_own_agent_may_look_with_commands(project):  # noqa: F811
    (project / ".anka" / "agents").mkdir(parents=True)
    (project / ".anka" / "agents" / "a.md").write_text(AUDITOR)

    async def helper(first, count):
        return call("run_command", command="wc -l cart.py") if count == 1 else "Fine."

    agent, _gateway, events = make(project)
    ask = call("ask_agent", agent="auditor", task="Count")
    agent.gateway = gateway = ByConversation(ask, "Done.", helper=helper)
    await agent.run("check it", model=MODEL)
    assert "exit code 0" in gateway.helpers[1].messages[-1].content and not events.asked


def test_the_ranked_map_puts_the_code_everything_leans_on_first(tmp_path):
    (tmp_path / "core.py").write_text(
        "def read_settings(path):\n    pass\n\ndef write_settings(path, data):\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "helper.py").write_text(
        "from core import read_settings\n\ndef format_line(text):\n    return read_settings(text)\n",
        encoding="utf-8",
    )
    for number in range(4):
        (tmp_path / f"use{number}.py").write_text(
            "from core import read_settings, write_settings\nfrom helper import format_line\n"
            f"def task_{number}():\n    write_settings('a', read_settings('b'))\n",
            encoding="utf-8",
        )
    (tmp_path / "test_core.py").write_text(
        "from core import read_settings\n\ndef test_read():\n    read_settings('x')\n",
        encoding="utf-8",
    )
    # A word of another language is no use of a Python name.
    (tmp_path / "page.js").write_text("const format_line = 1\n", encoding="utf-8")
    files = sorted(item.name for item in tmp_path.iterdir())
    lines = CodeMap(tmp_path).ranked(files)
    listed = [line for line in lines if not line.startswith(" ")]
    assert listed == ["core.py", "helper.py"]  # Files nobody uses, and tests, are not listed.
    assert lines[1:3] == ["  1: def read_settings(path)", "  4: def write_settings(path, data)"]
    assert CodeMap(tmp_path).ranked(files, budget=80) == lines[:3]
    assert CodeMap(tmp_path).ranked(["page.js"]) == []


async def test_a_project_with_enough_code_starts_with_the_ranked_map(project):  # noqa: F811
    small, gateway, _events = make(project, "Hi.")
    await small.run("hello", model=MODEL)
    assert "Code map" not in gateway.requests[0].system_prompt  # Two files: the list says enough.

    (project / "core.py").write_text("def read_settings(path):\n    pass\n", encoding="utf-8")
    for number in range(30):
        (project / f"use{number}.py").write_text(
            f"from core import read_settings\n\ndef task_{number}():\n    read_settings('a')\n",
            encoding="utf-8",
        )
    big, gateway, _events = make(project, "Hi.")
    await big.run("hello", model=MODEL)
    prompt = gateway.requests[0].system_prompt
    assert "Code map" in prompt and "core.py\n  1: def read_settings(path)" in prompt
    narrow, gateway, _events = make(project, "Hi.", window=8_000)
    await narrow.run("hello", model=MODEL)
    assert "Code map" not in gateway.requests[0].system_prompt  # A small window keeps its room.


def test_what_was_read_is_kept_for_the_next_run_and_a_changed_file_is_read_again(
    tmp_path, monkeypatch
):
    import os

    from anka.agent import symbols

    root = tmp_path / "project"
    root.mkdir()
    (root / "core.py").write_text("def read_settings(path):\n    pass\n", encoding="utf-8")
    (root / "app.py").write_text("def main():\n    read_settings(1)\n", encoding="utf-8")
    first = CodeMap(root, keep=True)
    assert first.find("read_settings", ["core.py", "app.py"])[0]
    first.save()
    assert symbols.kept_path(root).is_file()

    read = []
    real = symbols.symbols_of
    monkeypatch.setattr(
        symbols, "symbols_of", lambda rel, text: read.append(rel) or real(rel, text)
    )
    second = CodeMap(root, keep=True)
    assert second.find("read_settings", ["core.py", "app.py"])[0]
    assert read == []  # Both came from what was kept.

    (root / "core.py").write_text("def load_settings(path):\n    pass\n", encoding="utf-8")
    os.utime(root / "core.py", ns=(1, 1))
    third = CodeMap(root, keep=True)
    assert third.find("load_settings", ["core.py", "app.py"])[0]
    assert read == ["core.py"]

    # A broken file is no map: everything is read again, and nothing fails.
    symbols.kept_path(root).write_text('{"version": 1, "files": {"core.py": {"stamp": "x"}}}')
    read.clear()
    assert CodeMap(root, keep=True).find("main", ["core.py", "app.py"])[0]
    assert sorted(read) == ["app.py", "core.py"]
    # A map that is not kept writes nothing.
    other = tmp_path / "other"
    other.mkdir()
    CodeMap(other).save()
    assert not symbols.kept_path(other).exists()


def test_among_equal_hints_the_code_the_project_leans_on_comes_first(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    files = {
        "a_side.py": "def load_cart(x):\n    pass\n",
        "z_core.py": "def load_cart(x):\n    pass\ndef price_of(cart):\n    pass\n",
        "tests/test_cart.py": "def load_cart():\n    price_of(1)\n",
    }
    files |= {f"use_{n}.py": "from z_core import price_of\nprice_of(1)\n" for n in range(3)}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    code = CodeMap(root)
    assert code.request_hints("fix load_cart", list(files))[0].startswith("a_side.py")
    code.ranked(list(files))
    hints = code.request_hints("fix load_cart", list(files))
    assert [line.split(":")[0] for line in hints] == [
        "z_core.py",
        "a_side.py",
        "tests/test_cart.py",
    ]


def test_code_is_found_by_what_it_does_by_words_or_by_a_local_model(tmp_path):
    from anka.agent.symbols import Vectors

    root = tmp_path / "project"
    (root / "shop").mkdir(parents=True)
    files = {
        "shop/discounts.py": "def apply_code(cart, code):\n    pass\n",
        "shop/cart.py": "def total(items):\n    pass\n",
        "tests/test_discounts.py": "def test_apply_discount_code():\n    pass\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    code = CodeMap(root)
    lines, meaning = code.about("where are discount codes checked", list(files))
    assert not meaning
    assert lines[0].startswith("shop/discounts.py:1: def apply_code")
    assert lines[1].startswith("tests/test_discounts.py")  # Tests after the code they test.
    assert code.about("please", list(files)) == ([], False)

    asked = []

    def embed(texts):
        asked.append(list(texts))
        return [[1.0, 0.0] if "total" in text or "add up" in text else [0.0, 1.0] for text in texts]

    vectors = Vectors(root, "nomic")
    lines, meaning = code.about("add up the items", list(files), embed=embed, vectors=vectors)
    assert meaning and lines[0].startswith("shop/cart.py:1: def total")
    assert vectors.path.is_file() and len(asked[0]) == 3
    # The second search reads only the question: the definitions' vectors were kept.
    asked.clear()
    code.about("add up the items", list(files), embed=embed, vectors=Vectors(root, "nomic"))
    assert asked == [["add up the items"]]

    def broken(texts):
        raise ValueError("The model gave a different number of vectors")

    fallback, meaning = code.about(
        "discount", list(files), embed=broken, vectors=Vectors(root, "x")
    )
    assert not meaning and fallback[0].startswith("shop/discounts.py")


def test_a_turkish_request_finds_code_named_in_english(tmp_path):
    from anka.agent.turkish_words import english_words

    assert {"discount", "code", "check"} <= english_words("İndirim kodları nerede denetleniyor")
    assert "change" in english_words("son değişikliği geri al")  # k becomes ğ before an ending.
    assert english_words("indirimleri indir") == {"discount", "coupon", "download"}
    assert "calculate" not in english_words("toplamı hesapla", acts=False)
    assert "account" not in english_words("toplamı hesapla")  # hesapla is an act, not hesap.
    assert english_words("kitabı okuyalım dedi", acts=False) == set()

    root = tmp_path / "shop"
    root.mkdir()
    files = {
        "discounts.py": "def apply_code(cart, code):\n    pass\n",
        "cart.py": "def total(items):\n    pass\n",
        "texts.py": 'TURKISH = {"Discount": "İndirim kodu nerede denetleniyor"}\n',
    }
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    code = CodeMap(root)
    lines, _meaning = code.about("indirim kodu nerede denetleniyor", list(files))
    assert lines[0].startswith("discounts.py:1: def apply_code")
    # The Turkish words themselves do not find the project's own Turkish texts first.
    assert not lines[0].startswith("texts.py")
    hints = code.request_hints("sepetin toplamını düzelt", list(files))
    assert hints and hints[0].startswith("cart.py:1: def total")


def test_the_ranking_is_kept_and_made_again_only_when_a_file_changed(tmp_path, monkeypatch):
    import os

    from anka.agent import symbols

    root = tmp_path / "project"
    root.mkdir()
    (root / "core.py").write_text("def read_settings(path):\n    pass\n", encoding="utf-8")
    (root / "app.py").write_text("def main():\n    read_settings(1)\n", encoding="utf-8")
    files = ["core.py", "app.py"]
    first = CodeMap(root, keep=True)
    lines = first.ranked(files)
    assert lines[0] == "core.py" and first.importance["core.py"] > first.importance["app.py"]
    first.save()

    made = []
    real = CodeMap._rank
    monkeypatch.setattr(CodeMap, "_rank", lambda self, *a: made.append(1) or real(self, *a))
    second = CodeMap(root, keep=True)
    assert second.ranked(files) == lines and made == []  # Kept from the last run.
    assert second.importance == first.importance

    (root / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    os.utime(root / "app.py", ns=(1, 1))
    third = CodeMap(root, keep=True)
    assert third.ranked(files) == [] and made == [1]  # Nothing uses core.py any more.
    assert symbols.kept_path(root).is_file()
