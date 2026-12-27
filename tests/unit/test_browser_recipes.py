# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Browser recipes: learned from plain steps, kept as YAML, run again with the same limits."""

import os

import pytest

from anka.agent import browse
from anka.agent import browser_recipes as br


class FakeBrowsing:
    """Stands in for browse.Browsing: the same attributes and the same answers to its methods."""

    def __init__(self, items=None, url="https://shop.example/", text=""):
        self.items = list(items or [])
        self.url = url
        self.text = text
        self.places = set()
        self.calls = []

    def open(self, url, places=()):
        self.calls.append(("open", url))
        self.url = url
        self.places |= set(places)
        return f"Page at {url}. {self.text}"

    def number_named(self, name, fields):
        found = [
            i["id"]
            for i in self.items
            if " ".join(str(i.get("name") or "").split()).lower() == " ".join(name.split()).lower()
            and (i.get("field") if fields else i.get("interactive"))
        ]
        return found[0] if len(found) == 1 else None

    def perform(self, action, number=0, text="", start=0, enter=False, submit=False):
        self.calls.append((action, number, text, enter, submit))
        if action == "type":
            self.text = text
        else:
            self.url = self.url.rstrip("/") + "/results"
        return f"Page at {self.url}. {self.text}", None


SEARCH = {"id": 3, "tag": "input", "role": "searchbox", "name": "Search", "field": True,
          "interactive": True, "type": "search", "form": True, "form_method": "get"}  # fmt: skip
LINK = {"id": 9, "tag": "a", "role": "link", "name": "Cats are good", "interactive": True,
        "field": False}  # fmt: skip
SEND = {"id": 4, "tag": "button", "role": "button", "name": "Send message", "interactive": True,
        "field": False}  # fmt: skip
PASSWORD = {"id": 5, "tag": "input", "role": "textbox", "name": "Password", "field": True,
            "interactive": True, "password": True, "type": "password"}  # fmt: skip


def recipe(steps, name="first-result"):
    return {"name": name, "description": "Search", "inputs": ["input"], "steps": steps}


def test_plain_steps_become_open_type_and_click_and_refuse_the_rest():
    steps = br.plan_of("open example.org, search for cats, open the first result")
    assert steps == [
        {"do": "open", "url": "https://example.org"},
        {"do": "type", "name": "", "text": "cats"},
        {"do": "click", "name": "the first result"},
    ]
    turkish = br.plan_of("https://a.test/x'e git, kedi ara, ilk sonucu aç")
    assert turkish[0] == {"do": "open", "url": "https://a.test/x"}
    assert turkish[1]["text"] == "kedi"
    assert turkish[2] == {"do": "click", "name": "ilk sonucu"}
    with pytest.raises(br.RecipeError, match="does not know this step"):
        br.plan_of("open example.org, think about it")
    with pytest.raises(br.RecipeError):
        br.plan_of(" , ")


def test_a_recipe_file_with_a_secret_key_or_right_is_refused():
    base = {"name": "a", "steps": [{"do": "open", "url": "https://x.test"}]}
    for key in ("password", "token", "cookie", "model", "allow", "api_key"):
        with pytest.raises(br.RecipeError, match="not allowed"):
            br.validate({**base, key: "x"})
        with pytest.raises(br.RecipeError, match="unknown or forbidden"):
            br.validate({**base, "steps": [{"do": "open", "url": "https://x.test", key: "1"}]})


def test_a_broken_recipe_says_the_first_problem():
    with pytest.raises(br.RecipeError, match="a-z"):
        br.validate({"name": "../evil", "steps": [{"do": "open", "url": "https://x.test"}]})
    with pytest.raises(br.RecipeError, match="1 to 20"):
        br.validate({"name": "a", "steps": []})
    with pytest.raises(br.RecipeError, match="web address"):
        br.validate({"name": "a", "steps": [{"do": "open", "url": "file:///etc/passwd"}]})
    with pytest.raises(br.RecipeError, match="needs a web address"):
        br.validate({"name": "a", "steps": [{"do": "open", "url": "ftp://x"}]})
    with pytest.raises(br.RecipeError, match="text to type"):
        br.validate({"name": "a", "steps": [{"do": "type", "name": "Search"}]})
    with pytest.raises(br.RecipeError, match="not readable"):
        br.parse("name: [unclosed")
    with pytest.raises(br.RecipeError, match="list of keys"):
        br.parse("- just\n- a list\n")


def test_blanks_are_filled_and_a_missing_one_is_said():
    assert br.fill("https://x.test/?q={query}&n={n}", {"query": "cats", "n": "2"}) == (
        "https://x.test/?q=cats&n=2"
    )
    with pytest.raises(br.RecipeError, match="Say the value for query"):
        br.fill("q={query}", {})


def test_a_recipe_is_saved_whole_and_loads_back(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    kept = {"name": "first-result", "description": "Search, open a result", "inputs": ["input"],
            "steps": [{"do": "open", "url": "https://x.test", "host": "x.test"},
                      {"do": "type", "role": "searchbox", "name": "Search", "text": "{input}",
                       "enter": True}]}  # fmt: skip
    path = br.save(kept)
    assert path == tmp_path / "browser-recipes" / "first-result.yaml"
    assert br.load("first-result")["steps"][1]["text"] == "{input}"
    assert br.names() == ["first-result"]
    assert "Search" in path.read_text(encoding="utf-8")


def test_an_interrupted_save_keeps_the_old_file_and_leaves_no_half_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    old = {"name": "a", "steps": [{"do": "open", "url": "https://old.test"}]}
    br.save(old)
    new = {"name": "a", "steps": [{"do": "open", "url": "https://new.test"}]}

    def broken(src, dst):
        raise OSError("power cut")

    monkeypatch.setattr(br.os, "replace", broken)
    with pytest.raises(OSError):
        br.save(new)
    monkeypatch.setattr(br.os, "replace", os.replace)
    assert br.load("a")["steps"][0]["url"] == "https://old.test"
    assert sorted(p.name for p in (tmp_path / "browser-recipes").iterdir()) == ["a.yaml"]


def test_a_missing_recipe_is_said_and_the_folder_is_the_users_own(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    with pytest.raises(br.RecipeError, match="no browser recipe named nope"):
        br.load("nope")
    assert br.names() == []
    assert br.folder() == tmp_path / "browser-recipes"


def test_run_opens_clicks_and_types_by_name_and_checks_the_page_after():
    rec = recipe([
        {"do": "open", "url": "https://shop.example", "host": "shop.example"},
        {"do": "type", "role": "searchbox", "name": "Search", "text": "{input}", "enter": True},
        {"do": "click", "role": "link", "name": "Cats are good"},
    ])  # fmt: skip
    page = FakeBrowsing(items=[SEARCH, LINK])
    done = br.run(rec, {"input": "cats"}, page, allow=lambda place: True)
    assert done.splitlines()[0] == "1. opened https://shop.example"
    assert ("type", 3, "cats", True, False) in page.calls
    assert ("click", 9, "", False, False) in page.calls


def test_a_site_not_allowed_is_not_opened_and_nothing_else_runs():
    rec = recipe([{"do": "open", "url": "https://shop.example"}])
    page = FakeBrowsing()
    with pytest.raises(br.RecipeError, match="not allowed"):
        br.run(rec, {}, page)  # default allow refuses
    assert page.calls == []


def test_a_send_button_is_asked_each_time_and_refused_without_a_yes():
    rec = recipe([{"do": "click", "name": "Send message"}])
    page = FakeBrowsing(items=[SEND])
    asked = []
    with pytest.raises(br.RecipeError, match="needs your yes each time"):
        br.run(rec, {}, page, confirm=lambda what: asked.append(what) or False)
    assert asked and page.calls == []
    # A yes for this time sends it; the form may then be sent once.
    br.run(rec, {}, page, confirm=lambda what: True)
    assert page.calls == [("click", 4, "", False, True)]


def test_a_step_marked_ask_is_asked_even_if_its_name_looks_harmless():
    rec = recipe([{"do": "click", "name": "Open item", "ask": True}])
    page = FakeBrowsing(items=[{**LINK, "name": "Open item"}])
    with pytest.raises(br.RecipeError, match="needs your yes"):
        br.run(rec, {}, page)


def test_a_thing_missing_from_the_page_goes_to_the_model_only_then():
    rec = recipe([{"do": "click", "role": "link", "name": "Cats are good"}])
    page = FakeBrowsing(items=[{**LINK, "name": "Dogs"}])
    with pytest.raises(br.RecipeError, match="There is no"):
        br.run(rec, {}, page)
    helped = []
    br.run(rec, {}, page, locate=lambda step, items: helped.append(step) or 9)
    assert len(helped) == 1 and ("click", 9, "", False, False) in page.calls


def test_the_model_is_not_asked_for_a_risky_step_even_when_it_is_missing():
    rec = recipe([{"do": "click", "name": "Send message"}])
    page = FakeBrowsing(items=[{**LINK, "name": "Dogs"}])
    asked = []
    with pytest.raises(br.RecipeError, match="There is no"):
        br.run(rec, {}, page, locate=lambda step, items: asked.append(step) or 9)
    assert asked == []


def test_a_password_or_code_field_is_never_typed_into():
    rec = recipe([{"do": "type", "name": "Password", "text": "{input}"}])
    page = FakeBrowsing(items=[PASSWORD])
    with pytest.raises(br.RecipeError, match="does not type into this field"):
        br.run(rec, {"input": "hunter2"}, page)
    assert not any(call[0] == "type" for call in page.calls)


def test_a_page_that_does_not_show_the_typed_text_stops_the_recipe():
    rec = recipe([{"do": "type", "name": "Search", "text": "{input}", "enter": True}])

    class Silent(FakeBrowsing):
        def perform(self, action, number=0, text="", start=0, enter=False, submit=False):
            self.calls.append(action)
            return "Page at x. nothing here", None

    with pytest.raises(br.RecipeError, match="not as the step expects"):
        br.run(rec, {"input": "cats"}, Silent(items=[SEARCH]))


def test_learning_records_the_thing_used_and_its_blank_and_keeps_nothing_on_error():
    page = FakeBrowsing(items=[SEARCH, LINK], text="cats")
    learned = br.learn(
        "first-result", "Search and open the first result",
        "open shop.example, search for cats, click Cats are good",
        page, allow=lambda place: True,
    )  # fmt: skip
    assert learned["inputs"] == ["input"] and learned["sample"] == {"input": "cats"}
    kinds = [(s["do"], s.get("name")) for s in learned["steps"]]
    assert kinds == [("open", None), ("type", "Search"), ("click", "Cats are good")]
    assert learned["steps"][1]["text"] == "{input}" and learned["steps"][1]["enter"] is True
    # The learned recipe runs again for another word, on a page that is the same.
    again = FakeBrowsing(items=[SEARCH, LINK], text="dogs")
    br.run(learned, {"input": "dogs"}, again, allow=lambda place: True)
    assert ("type", 3, "dogs", True, False) in again.calls
    with pytest.raises(br.RecipeError):
        br.learn("x", "", "open shop.example, click Nothing here", FakeBrowsing(items=[SEARCH]),
                 allow=lambda place: True)  # fmt: skip


def test_learning_refuses_a_password_field_and_a_send_is_asked_while_learning():
    with pytest.raises(br.RecipeError, match="does not type"):
        br.learn("x", "", "search for hunter2 into Password", FakeBrowsing(items=[PASSWORD]),
                 allow=lambda place: True)  # fmt: skip
    with pytest.raises(br.RecipeError, match="needs a yes|may send"):
        br.learn("x", "", "click Send message", FakeBrowsing(items=[SEND]),
                 allow=lambda place: True)  # fmt: skip


def test_the_real_browsing_class_finds_things_by_name_without_a_browser(tmp_path):
    real = browse.Browsing("", lambda path: False)
    real.items = [SEARCH, LINK]
    assert real.number_named("Search", True) == 3
    assert real.number_named("Cats are good", False) == 9
    rec = recipe([{"do": "click", "role": "link", "name": "the first result"}])
    # No page is open: the real class says so, and the recipe reports it as a problem.
    with pytest.raises(br.RecipeError, match="No page is open"):
        br.run(rec, {}, real)


def test_a_recipe_name_cannot_leave_the_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    with pytest.raises(br.RecipeError, match="a-z"):
        br.path_of("..\\x")
    assert os.path.commonpath([str(br.path_of("ok-1"))]) == str(
        tmp_path / "browser-recipes" / "ok-1.yaml"
    )


TURKISH_STEPS = [
    ("python.org'u aç", {"do": "open", "url": "https://python.org"}),
    ("python.org'a git", {"do": "open", "url": "https://python.org"}),
    ("arama kutusuna kedi yaz", {"do": "type", "name": "", "text": "kedi"}),
    ("kedi ara", {"do": "type", "name": "", "text": "kedi"}),
    ("Kaydet düğmesine bas", {"do": "click", "name": "Kaydet"}),
    ("ilk sonucu aç", {"do": "click", "name": "ilk sonucu"}),
    ("ilk sonuca tıkla", {"do": "click", "name": "ilk sonuca"}),
    ("İndir'e tıkla", {"do": "click", "name": "İndir"}),
    ("İndir’e tıkla", {"do": "click", "name": "İndir"}),
    ("Indire tıkla", {"do": "click", "name": "Indire"}),
]


@pytest.mark.parametrize("step, expected", TURKISH_STEPS)
def test_turkish_steps_put_the_verb_at_the_end(step, expected):
    assert br.plan_of(step) == [expected]


def test_a_comma_inside_quotes_does_not_split_a_step():
    steps = br.plan_of('open shop.example, click "Ürün, Kırmızı", search for cats')
    assert steps[1] == {"do": "click", "name": "Ürün, Kırmızı"}
    assert len(steps) == 3


def test_a_step_not_understood_is_named_not_dropped():
    with pytest.raises(br.RecipeError, match="zıpla"):
        br.plan_of("python.org'u aç, bir şey zıpla, kedi ara")


def test_a_blank_in_the_address_is_encoded_and_only_in_path_or_query():
    assert br.fill_url("https://shop.example/s?q={query}", {"query": "a b&c/d"}) == (
        "https://shop.example/s?q=a%20b%26c%2Fd"
    )
    assert br.fill_url("https://shop.example/items/{id}", {"id": "../x"}) == (
        "https://shop.example/items/..%2Fx"
    )


def test_a_blank_in_scheme_host_or_port_is_refused_when_the_recipe_is_read():
    for url in ("https://{host}/x", "{scheme}://shop.example", "https://shop.example:{port}/"):
        with pytest.raises(br.RecipeError, match="address"):
            br.validate({"name": "a", "steps": [{"do": "open", "url": url}]})


def test_the_run_never_moves_the_host_of_an_address():
    rec = recipe(
        [{"do": "open", "url": "https://shop.example/s?q={input}", "host": "shop.example"}]
    )
    page = FakeBrowsing()
    br.run(rec, {"input": "x@evil.example/"}, page, allow=lambda place: True)
    assert page.calls == [("open", "https://shop.example/s?q=x%40evil.example%2F")]
