# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signed-in sessions of sites: what is kept, where, for which site, and how it is forgotten."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from anka.agent import browse, pages, play, sign_in
from anka.cli import plain_words, sign_in_console

POSIX = os.name == "posix"


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A config folder of the test's own; no real home and no real key store."""
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(sign_in, "_key", lambda: None)
    monkeypatch.setattr(sign_in, "_has_crypto", lambda: False)
    return tmp_path / "cfg" / "sign-ins"


def cookie(name, domain, value="v", **extra):
    base = {"name": name, "value": value, "domain": domain, "path": "/", "secure": True}
    base.update(extra)
    return base


def test_keeps_only_cookies_of_the_site_and_its_parents(home):
    kept = sign_in.keep(
        [
            cookie("sid", "shop.example.com", extra_field="x"),
            cookie("parent", ".example.com"),
            cookie("tracker", "ads.other.net"),
            cookie("similar", "notexample.com"),
            "not a cookie",
        ],
        "shop.example.com",
    )
    assert [c["name"] for c in kept] == ["sid", "parent"]
    # Only the fields a browser needs go into the file: no other fields of the browser's.
    assert "extra_field" not in kept[0]


def test_save_and_load_by_the_same_host_only(home):
    assert sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")]) == 1
    assert [c["name"] for c in sign_in.load("shop.example.com")] == ["sid"]
    assert sign_in.cookies_for("https://shop.example.com/cart") == sign_in.load("shop.example.com")
    # Another site, a sub-site of it, or a plain address gets nothing of it.
    assert sign_in.cookies_for("https://example.com/") == []
    assert sign_in.cookies_for("https://other.shop.example.com/") == []
    assert sign_in.cookies_for("http://shop.example.com/") == []
    assert sign_in.cookies_for("http://localhost:8000/") == []


@pytest.mark.skipif(not POSIX, reason="Windows has no file modes")
def test_folder_and_file_are_private(home):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    assert stat.S_IMODE(os.stat(home).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(home / "shop.example.com.json").st_mode) == 0o600


def test_refuses_a_save_without_a_sign_in_and_keeps_the_old_one(home):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    with pytest.raises(sign_in.SignInError):
        sign_in.save("shop.example.com", [cookie("x", "ads.other.net")])
    assert [c["name"] for c in sign_in.load("shop.example.com")] == ["sid"]


def test_a_failed_write_keeps_the_old_session(home, monkeypatch):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])

    def broken(target, data):
        raise OSError("disk full")

    monkeypatch.setattr(sign_in, "atomic_write", broken)
    with pytest.raises(OSError):
        sign_in.save("shop.example.com", [cookie("new", "shop.example.com")])
    assert [c["name"] for c in sign_in.load("shop.example.com")] == ["sid"]


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example.com/",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://printer.test/",
        "ftp://shop.example.com/",
        "shop.example.com",
    ],
)
def test_only_secure_addresses_of_names_count(url):
    assert sign_in.host_of(url) == ""


def test_host_names_cannot_leave_the_folder(home):
    for bad in ("../etc", "a/b", "..", "con.", "x" * 300 + ".com"):
        with pytest.raises(sign_in.SignInError):
            sign_in.save(bad, [cookie("sid", bad)])
    assert not (home.parent / "etc.json").exists()


def test_a_damaged_or_foreign_file_is_no_session(home):
    home.mkdir(parents=True)
    (home / "shop.example.com.json").write_text("{not json", encoding="utf-8")
    assert sign_in.load("shop.example.com") == []
    (home / "shop.example.com.json").write_text(
        '{"host": "other.example.com", "cookies": []}', encoding="utf-8"
    )
    assert sign_in.load("shop.example.com") == []


def test_sealed_file_without_a_key_is_no_session(home):
    home.mkdir(parents=True)
    (home / "shop.example.com.json").write_bytes(sign_in._MARK + b"token")
    assert sign_in.load("shop.example.com") == []


def test_forget_and_names(home):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    sign_in.save("mail.example.org", [cookie("m", "mail.example.org")])
    assert sign_in.names() == ["mail.example.org", "shop.example.com"]
    assert sign_in.forget("shop.example.com") is True
    assert sign_in.forget("shop.example.com") is False
    assert sign_in.names() == ["mail.example.org"]


class FakeClient:
    """Stands in for the DevTools connection: the same call and close as the real one."""

    def __init__(self, cookies):
        self.cookies = cookies
        self.calls = []
        self.closed = False

    def call(self, method, params=None):
        self.calls.append(method)
        if method == "Network.getAllCookies":
            return {"cookies": self.cookies}
        raise AssertionError(method)

    def close(self):
        self.closed = True


class FakeWindow(sign_in.Window):
    """A window with the real class's methods; only its browser is missing."""

    def __init__(self, cookies):
        self.client = FakeClient(cookies)
        self.proc = None
        self.guards = sign_in._Guards()
        self.closed = False

    def close(self):
        self.closed = True
        self.client.close()


def test_finish_keeps_the_sign_in_and_closes_the_window(home, monkeypatch):
    window = FakeWindow([cookie("sid", "shop.example.com"), cookie("ad", "ads.net")])
    monkeypatch.setattr(sign_in, "open_window", lambda browser, url, headless=False: window)
    assert sign_in.begin("/bin/browser", "https://shop.example.com/login") == "shop.example.com"
    assert sign_in.finish("shop.example.com") == 1
    assert window.closed
    assert [c["name"] for c in sign_in.load("shop.example.com")] == ["sid"]


def test_a_finish_without_a_sign_in_keeps_the_old_session(home, monkeypatch):
    sign_in.save("shop.example.com", [cookie("old", "shop.example.com")])
    window = FakeWindow([])  # The user did not sign in: nothing to keep.
    monkeypatch.setattr(sign_in, "open_window", lambda browser, url, headless=False: window)
    sign_in.begin("/bin/browser", "https://shop.example.com/")
    with pytest.raises(sign_in.SignInError):
        sign_in.finish("shop.example.com")
    assert window.closed
    assert [c["name"] for c in sign_in.load("shop.example.com")] == ["old"]


def test_finish_without_a_window_says_so(home):
    with pytest.raises(sign_in.SignInError):
        sign_in.finish("never.example.com")


def test_a_second_begin_closes_the_first_window(home, monkeypatch):
    first, second = FakeWindow([]), FakeWindow([])
    windows = iter([first, second])
    monkeypatch.setattr(sign_in, "open_window", lambda *a, **k: next(windows))
    sign_in.begin("/bin/browser", "https://shop.example.com/")
    sign_in.begin("/bin/browser", "https://shop.example.com/")
    assert first.closed and not second.closed
    sign_in.end_all()
    assert second.closed


def stub_page(monkeypatch):
    """The page's own answers are stubbed: the listing and the address, nothing more."""
    monkeypatch.setattr(play, "_call", lambda client, function, *args: {"items": []})
    monkeypatch.setattr(
        play,
        "_evaluate",
        lambda client, expression: "Shop" if "title" in expression else "https://shop.example.com/",
    )


def test_browsing_sends_a_site_session_only_when_signed_in_allowed(home, monkeypatch):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    stub_page(monkeypatch)
    seen = []

    @contextmanager
    def fake_open(browser, url, width, inside, stop, result, places=(), cookies=()):
        seen.append(list(cookies))
        yield SimpleNamespace(client=SimpleNamespace(deadline=0.0))

    monkeypatch.setattr(pages, "open_page", fake_open)
    session = browse.Browsing("/bin/browser", lambda path: True)
    session.signed_in = False
    session.open("https://shop.example.com/")
    session.signed_in = True
    session.approved_hosts = {"shop.example.com"}
    session.open("https://shop.example.com/")
    session.open("https://other.example.com/")
    assert seen[0] == []
    assert [c["name"] for c in seen[1]] == ["sid"]
    assert seen[2] == []


def test_the_page_says_it_is_signed_in(home, monkeypatch):
    @contextmanager
    def fake_open(browser, url, width, inside, stop, result, places=(), cookies=()):
        result.session = "shop.example.com" if cookies else ""
        yield SimpleNamespace(client=SimpleNamespace(deadline=0.0))

    stub_page(monkeypatch)
    monkeypatch.setattr(pages, "open_page", fake_open)
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com", value="SECRETVALUE123")])
    session = browse.Browsing("/bin/browser", lambda path: True)
    session.signed_in = True
    session.approved_hosts = {"shop.example.com"}
    text = session.open("https://shop.example.com/")
    assert "Signed in to shop.example.com" in text
    # The cookie value itself never reaches the text the model reads.
    assert "SECRETVALUE123" not in text


@pytest.mark.parametrize(
    "sentence, name",
    [
        ("sign in to shop.example.com", "sign_in"),
        ("Sign in to https://shop.example.com/login", "sign_in"),
        ("shop.example.com'a giriş yap", "sign_in"),
        ("shop.example.com sitesine giriş yap", "sign_in"),
        ("I am signed in to shop.example.com", "sign_in_done"),
        ("shop.example.com'a giriş yaptım", "sign_in_done"),
        ("sign me out of shop.example.com", "sign_in_forget"),
        ("shop.example.com oturumunu unut", "sign_in_forget"),
        ("which sites am I signed in to", "sign_in_list"),
        ("hangi sitelerde oturumum açık", "sign_in_list"),
    ],
)
def test_plain_sentences_start_the_sign_in_actions(sentence, name):
    found = plain_words.pick(sentence)
    assert found is not None and found[0] == name


@pytest.mark.parametrize(
    "sentence",
    [
        "sign in",
        "I need a sign for the door",
        "give me a sign-in form for the login page",
        "shop.example.com'a giriş yapmanın yolunu anlat",
    ],
)
def test_near_misses_stay_normal_requests(sentence):
    found = plain_words.pick(sentence)
    assert found is None or found[0] not in {
        "sign_in",
        "sign_in_done",
        "sign_in_forget",
        "sign_in_list",
    }


def test_console_reads_the_site_out_of_the_sentence(home, monkeypatch):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    printed = []

    class Console:
        def print(self, text):
            printed.append(str(text))

    class Shell:
        console = Console()

        class agent:
            class toolbox:
                browser = "/bin/browser"

    import asyncio

    asyncio.run(sign_in_console.command(Shell(), "sign me out of shop.example.com"))
    assert printed[-1] == "Forgot the sign-in of shop.example.com."
    asyncio.run(sign_in_console.command(Shell(), "which sites am I signed in to"))
    assert "shop.example.com" not in printed[-1]  # Forgotten now: the list is empty.


def test_real_window_starts_and_gives_its_cookies(home):
    """A real browser, headless and with a new profile: it starts, is asked, and is closed."""
    browser = pages.find_browser()
    if not browser:
        pytest.skip("no browser to start here")
    window = sign_in.open_window(browser, "https://shop.example.com/", headless=True)
    try:
        assert window.cookies() == []
    finally:
        window.close()
    assert window.proc.poll() is not None  # the browser has ended with its window


def test_a_site_needs_its_own_yes_in_the_conversation(home, monkeypatch):
    sign_in.save("shop.example.com", [cookie("sid", "shop.example.com")])
    sign_in.save("bank.example.org", [cookie("b", "bank.example.org")])
    stub_page(monkeypatch)
    seen = []

    @contextmanager
    def fake_open(browser, url, width, inside, stop, result, places=(), cookies=()):
        seen.append([c["name"] for c in cookies])
        yield SimpleNamespace(client=SimpleNamespace(deadline=0.0))

    monkeypatch.setattr(pages, "open_page", fake_open)
    session = browse.Browsing("/bin/browser", lambda path: True)
    session.signed_in = True
    session.approved_hosts = {"shop.example.com"}
    session.open("https://shop.example.com/")
    session.open("https://bank.example.org/")  # Signed in elsewhere, but not approved: signed out.
    assert seen == [["sid"], []]


def test_the_plain_sentence_for_this_conversation_is_the_one_yes(home):
    found = plain_words.pick("use my sign-in at shop.example.com in this conversation")
    assert found == ("sign_in_use", "use my sign-in at shop.example.com in this conversation")
    assert plain_words.pick("use my sign-in at shop.example.com") is None


def test_the_sign_ins_are_left_out_of_the_backup_and_the_sandbox():
    from anka.cli import backup_cmd
    from anka.execution import isolation

    assert "sign-ins" not in backup_cmd.FOLDERS
    assert backup_cmd.SECRET_NAME.search("sign-ins")
    assert ".anka/sign-ins" in isolation.SECRET_PATHS


def test_a_name_with_a_newline_is_no_site(home):
    # The address parser drops the line break, so the name that comes out is a plain name.
    assert "\n" not in sign_in.host_of("https://shop.example.com\n.evil.com/")
    with pytest.raises(sign_in.SignInError):
        sign_in.save("shop.example.com\nx", [cookie("sid", "shop.example.com")])


def test_without_the_cryptography_package_the_user_is_told_it_is_plain(home):
    assert sign_in.sealed() is False
