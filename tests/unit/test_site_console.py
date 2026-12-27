# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's learn and do sentences for browser recipes: parsed, allowed and refused."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.agent import browser_recipes as br
from anka.cli import site_console


class Console:
    def __init__(self):
        self.lines = []

    def print(self, text, *args, **kwargs):
        self.lines.append(str(text))


def shell(browser="/usr/bin/true"):
    toolbox = SimpleNamespace(browser=browser, inside_project=lambda path: False)
    return SimpleNamespace(
        agent=SimpleNamespace(toolbox=toolbox, gateway=None),
        console=Console(),
        screen=SimpleNamespace(choose_async=_no_choice),
        _model_name=lambda: "m",
    )


async def _no_choice(question, options, default):
    return ""


def test_learn_and_do_sentences_are_parsed_in_english_and_turkish():
    found = site_console.LEARN.match("learn this as shop: open shop.example, search for cats")
    assert found.group("name") == "shop"
    assert found.group("steps") == "open shop.example, search for cats"
    turkish = site_console.LEARN.match("bunu alisveris olarak öğren: shop.example adresini aç")
    assert turkish.group("name") == "alisveris"
    assert site_console.DO.match("do shop for dogs").group("word") == "dogs"
    assert site_console.DO_TR.match("alisveris icin kopek yap").group("word2") == "kopek"
    # Near misses are not a learn or a do: a question about a recipe goes to the model.
    assert site_console.LEARN.match("learn this") is None
    assert site_console.DO.match("do the tests") is None
    assert site_console.DO.match("can you do it?") is None


def test_a_site_is_allowed_only_when_the_user_named_its_host():
    allow = site_console._allowed_by("learn this as shop: open shop.example, search for cats")
    assert allow("shop.example:443")
    assert not allow("evil.example:443")
    assert not allow(":443")


def test_a_run_from_the_chat_refuses_a_send_it_cannot_ask_for(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    sent = []

    def fake_run(recipe, values, session, allow, confirm, locate=None):
        sent.append(confirm('click "Send"'))
        return "done"

    monkeypatch.setattr(br, "load", lambda name: {"name": name, "steps": []})
    monkeypatch.setattr(br, "run", fake_run)
    monkeypatch.setattr(
        site_console.browse, "Browsing", lambda *a: SimpleNamespace(close=lambda: None)
    )
    console = shell()
    asyncio.run(site_console.command(console, "do shop for cats"))
    assert sent == [False]
    assert any("done" in line for line in console.console.lines)


def test_a_recipe_problem_is_said_and_nothing_is_run(monkeypatch):
    monkeypatch.setattr(
        site_console.browse, "Browsing", lambda *a: SimpleNamespace(close=lambda: None)
    )
    console = shell()
    monkeypatch.setattr(
        br, "learn", lambda *a, **k: (_ for _ in ()).throw(br.RecipeError("no such field"))
    )
    asyncio.run(site_console.command(console, "learn this as shop: search for cats"))
    assert any("no such field" in line for line in console.console.lines)


def test_no_browser_is_said_plainly(monkeypatch):
    monkeypatch.setattr(br, "load", lambda name: {"name": name, "steps": []})
    with pytest.raises(RuntimeError, match="No browser"):
        asyncio.run(site_console.command(shell(browser=None), "do shop for cats"))


def test_a_sentence_that_is_neither_learn_nor_do_gets_the_usage():
    with pytest.raises(RuntimeError, match="Say it as"):
        asyncio.run(site_console.command(shell(), "make me a website"))


def test_a_recipe_may_open_the_sites_its_own_steps_name():
    recipe = {
        "steps": [{"do": "open", "url": "https://shop.example/a"}, {"do": "click", "name": "x"}]
    }
    allow = site_console._allowed_by("do shop for cats", site_console._hosts_of(recipe))
    assert allow("shop.example:443")
    assert not allow("other.example:443")


def test_turkish_do_sentences_name_the_word_in_either_order():
    assert site_console.DO_TR.match("shop için kedi yap").group("word2") == "kedi"
    assert site_console.DO_TR.match("shop işini kedi için yap").group("word") == "kedi"


def test_plain_sentences_pick_a_learned_recipe_only_when_it_exists(monkeypatch, tmp_path):
    from anka.agent import browser_recipes
    from anka.cli import plain_words

    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    browser_recipes.save({"name": "shop", "steps": [{"do": "open", "url": "https://a.example"}]})
    assert plain_words.pick("shop işini kedi için yap") == ("site_do", "shop işini kedi için yap")
    assert plain_words.pick("shop için kedi yap") == ("site_do", "shop için kedi yap")
    assert plain_words.pick("do nothing for cats") is None
    learn = "learn this as shop2: open a.example, search for cats"
    assert plain_words.pick(learn) == ("site_learn", learn)


def test_a_risky_step_runs_only_after_a_yes_in_the_console(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    seen = []

    def fake_run(recipe, values, session, allow, confirm, locate=None):
        seen.append(confirm('click "Send"'))
        return "done"

    async def yes(question, options, default):
        seen.append(question)
        return "yes"

    monkeypatch.setattr(br, "load", lambda name: {"name": name, "steps": []})
    monkeypatch.setattr(br, "run", fake_run)
    monkeypatch.setattr(
        site_console.browse, "Browsing", lambda *a: SimpleNamespace(close=lambda: None)
    )
    console = shell()
    console.screen.choose_async = yes
    asyncio.run(site_console.command(console, "do shop for cats"))
    assert seen[1:] == [True] and "may send" in seen[0]


class Reply:
    def __init__(self, text):
        self.text = text


class Gateway:
    def __init__(self, text):
        self.text = text
        self.asked = []

    async def execute_request(self, request):
        self.asked.append(request.messages[0].content)
        return Reply(self.text)


def test_the_model_names_a_number_that_is_on_the_page_or_nothing(monkeypatch):
    items = [
        {"id": 9, "tag": "a", "role": "link", "name": "Cats", "interactive": True, "field": False},
    ]

    async def ask(text):
        gateway = Gateway(text)
        console = shell()
        console.agent.gateway = gateway
        loop = asyncio.get_running_loop()
        locate = site_console._locator(console, loop, "m")
        found = await asyncio.to_thread(locate, {"do": "click", "name": "Cats"}, items)
        return found, gateway

    found, gateway = asyncio.run(ask("9"))
    assert found == 9
    assert "Things:" in gateway.asked[0] and "[9]" in gateway.asked[0]
    assert asyncio.run(ask("0"))[0] is None
    assert asyncio.run(ask("42"))[0] is None  # not a thing of the page
