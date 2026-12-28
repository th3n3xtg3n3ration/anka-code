# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The site check's report: one head line, each problem once in a plain sentence, and no heap."""

import asyncio
import contextlib
import threading
from pathlib import Path
from types import SimpleNamespace

from anka.agent import site_check, site_server
from anka.cli import language, plain_words
from anka.cli.shell import AnkaInteractiveShell as Shell

PHONE, WIDE = site_check.PHONE, site_check.WIDE


def _report(*rows):
    report = site_check.Report(status="ok", checked=["index.html", "menu.html"], presses=6)
    for row in rows:
        report.add(*row)
    return report


PLANTED = [
    ("index.html", PHONE, "", "picture does not load: ekmek.png"),
    ("index.html", PHONE, "", "HTTP 404: http://127.0.0.1:8080/ekmek.png"),
    ("index.html", WIDE, "", "picture does not load: ekmek.png"),
    ("index.html", WIDE, "", "HTTP 404: http://127.0.0.1:8080/ekmek.png"),
    ("index.html", WIDE, "Contact", "pressed; HTTP 404: http://127.0.0.1:8080/yok.html"),
    (
        "index.html",
        WIDE,
        "Show hours",
        "pressed; script error: ReferenceError: hours is not defined (app.js:2)",
    ),
    ("index.html", PHONE, "", "wider than the window: div ends at 908 px"),
    ("menu.html", PHONE, "", "the page is 980 px wide in a 390 px window"),
    ("menu.html", PHONE, "", "wider than the window: h1 ends at 972 px"),
]


def test_the_head_line_counts_the_problems_once_each():
    report = _report(*PLANTED)
    assert report.summary() == "Site checked: 2 pages, 6 buttons, 5 problems"


def test_a_picture_and_its_404_at_two_widths_are_one_sentence():
    lines = _report(*PLANTED).lines()
    assert lines[0] == "The picture ekmek.png is missing"
    assert sum("ekmek" in line for line in lines) == 1


def test_each_planted_problem_reads_as_one_plain_sentence():
    lines = _report(*PLANTED).lines()
    assert lines == [
        "The picture ekmek.png is missing",
        "The link Contact leads nowhere: yok.html is missing",
        "The button Show hours does nothing: ReferenceError: hours is not defined (app.js:2)",
        "On a phone the page index.html is wider than the screen, because div reaches 908 px",
        "On a phone the page menu.html is wider than the screen, because h1 reaches 972 px",
    ]


def test_a_wide_page_at_both_widths_says_no_width():
    report = _report(
        ("about.html", PHONE, "", "wider than the window: pre ends at 700 px"),
        ("about.html", WIDE, "", "wider than the window: pre ends at 700 px"),
    )
    assert report.lines() == [
        "The page about.html is wider than the screen, because pre reaches 700 px"
    ]


def test_at_most_eight_lines_and_the_rest_is_counted_with_the_command():
    rows = [
        ("p.html", WIDE, f"Button {n}", f"pressed; script error: boom {n} (a{n}.js:1)")
        for n in range(11)
    ]
    lines = _report(*rows).lines()
    assert len(lines) == 9
    assert lines[-1] == "and 3 more: /check-site all"


def test_the_model_reads_merged_lines_with_file_and_place():
    text = _report(*PLANTED).for_model()
    assert text.count("ekmek.png") == 1
    assert (
        "- button Show hours does nothing: ReferenceError: hours is not defined (app.js:2)" in text
    )
    assert "(phone width): h1 ends at 972 px" in text


def test_the_turkish_console_says_it_in_turkish(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "tr")
    lines = _report(*PLANTED).lines()
    assert lines[0] == "ekmek.png resmi eksik"
    assert lines[3].startswith("Telefonda index.html sayfası ekrandan geniş")
    assert "Site denendi: 2 sayfa, 6 düğme, 5 sorun" == _report(*PLANTED).summary()


def test_the_consent_names_the_folder_by_its_last_name_in_turkish(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "tr")
    plan = site_server.Plan("static", "", None, "", "")
    text = site_check.consent_text(plan, Path("/a/very/long/path/to/proj"))
    assert text.startswith("Anka'nın kendi dosya sunucusu, proj klasörü için")
    assert "/a/very/long" not in text


def test_forms_are_asked_for_in_plain_words_and_not_mistaken_for_a_check():
    assert plain_words.pick("test the site and send the forms too") == ("site_forms", "")
    assert plain_words.pick("siteyi dene, formları da gönder") == ("site_forms", "")
    assert plain_words.pick("siteyi dene") == ("site_check", "")


class _Console:
    def __init__(self):
        self.lines = []

    def print(self, text, *args, **kwargs):
        self.lines.append(str(getattr(text, "plain", text)))


def _shell(report, answer):
    asked, sent = [], []

    async def choose(question, options, default):
        asked.append((question, [option.value for option in options]))
        return answer

    async def run_agent(text, **kwargs):
        sent.append(text)

    async def check_site_now(start_only=False, forms=False):
        return report, ""

    fake = SimpleNamespace(
        agent=SimpleNamespace(check_site_now=check_site_now),
        console=_Console(),
        screen=SimpleNamespace(choose_async=choose),
        _run_agent=run_agent,
    )
    return fake, asked, sent


def test_a_check_asked_by_hand_offers_the_repair_and_yes_sends_the_list(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "en")
    fake, asked, sent = _shell(_report(*PLANTED), "yes")
    asyncio.run(Shell._command_check_site(fake, ""))
    assert asked == [("Shall I repair them?", ["yes", "no"])]
    assert sent and "The site check found these problems" in sent[0]
    assert fake.console.lines[0].startswith("Site checked:")


def test_no_repair_is_sent_when_the_user_says_no_or_all_is_well():
    fake, asked, sent = _shell(_report(*PLANTED), "no")
    asyncio.run(Shell._command_check_site(fake, ""))
    assert sent == []
    clean = site_check.Report(status="ok", checked=["index.html"], presses=2)
    fake, asked, sent = _shell(clean, "yes")
    asyncio.run(Shell._command_check_site(fake, ""))
    assert asked == [] and sent == []
    assert fake.console.lines == ["Site checked: 1 page, 2 buttons, 0 problems"]


def test_the_proof_card_has_one_line_for_the_site_check_and_none_when_absent():
    from anka.desktop import review

    clean = {
        "check": "site_check",
        "status": "ok",
        "summary": "Site checked: 2 pages, 6 buttons, 0 problems",
        "problems": [],
        "pictures": [],
    }
    items = review.proof_card([], [clean], None)["items"]
    site = [item for item in items if item["key"] == "site_check"]
    assert [(item["state"], item["text"]) for item in site] == [
        ("ok", "Site checked: 2 pages, 6 buttons, 0 problems")
    ]
    problem = dict(clean, summary="Site checked: 1 page, 6 buttons, 1 problems", problems=["x"])
    problem["pictures"] = ["/tmp/shot.png"]
    site = [
        item
        for item in review.proof_card([], [problem], None)["items"]
        if item["key"] == "site_check"
    ]
    assert site[0]["state"] == "warning" and site[0]["picture"] == "/tmp/shot.png"
    assert not [
        item for item in review.proof_card([], [], None)["items"] if item["key"] == "site_check"
    ]


def test_a_picture_missing_on_several_pages_is_said_once_with_its_pages():
    report = _report(
        ("a.html", PHONE, "", "picture does not load: ekmek.png"),
        ("b.html", PHONE, "", "HTTP 404: http://127.0.0.1:8080/ekmek.png"),
        ("a.html", WIDE, "", "picture does not load: ekmek.png"),
    )
    assert report.lines() == ["The picture ekmek.png is missing (on a.html, b.html)"]
    assert report.for_model().count("ekmek.png") == 1
    assert "(on a.html, b.html)" in report.for_model()


def test_a_picture_on_four_pages_is_counted_in_turkish(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "tr")
    report = _report(
        *[(f"p{n}.html", WIDE, "", "picture does not load: logo.png") for n in range(4)]
    )
    assert report.lines() == ["logo.png resmi eksik (4 sayfada)"]


def test_a_page_the_time_runs_out_on_keeps_what_was_found_and_is_named(tmp_path, monkeypatch):
    from anka.agent.devtools import Closed

    def look(browser, url, width, name, root, inside, stop, report, timer, *more):
        timer.start()  # A page that opened: the check's time has started.
        report.add(name, width, "", f"picture does not load: {name}.png")
        if name == "slow.html":
            raise Closed("the time limit was reached")

    monkeypatch.setattr(site_check, "_look", look)
    report = site_check.sweep(
        "chrome", "http://127.0.0.1:1", ["", "slow.html", "last.html"], tmp_path, threading.Event()
    )
    assert report.checked == ["/", "slow.html", "last.html"]
    assert report.unfinished == ["slow.html"] and report.cut_short
    assert len(report.findings()) == 3
    assert "slow.html" in report.lines()[-1]


def test_a_site_picture_reaches_the_window_only_from_anka_s_own_folder(tmp_path, monkeypatch):
    from anka.desktop import api

    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    kept = tmp_path / "config" / "site-checks"
    kept.mkdir(parents=True)
    inside = kept / "abc-1280.png"
    inside.write_bytes(b"\x89PNG data")
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"\x89PNG other")
    card = {
        "items": [
            {"key": "site_check", "state": "warning", "text": "x", "picture": str(inside)},
            {"key": "site_check", "state": "warning", "text": "y", "picture": str(outside)},
        ]
    }
    first, second = api._card_pictures(card)["items"]
    assert first["picture_url"].startswith("data:image/png;base64,")
    assert "picture" not in first and "picture_url" not in second and "picture" not in second


def test_a_browser_that_never_gets_ready_is_said_once_and_not_per_page(tmp_path, monkeypatch):
    from anka.agent.devtools import Closed

    def look(browser, url, width, name, root, inside, stop, report, timer, *more):
        raise Closed("the browser did not open a page")  # Before any page: the timer never started.

    monkeypatch.setattr(site_check, "_look", look)
    report = site_check.sweep(
        "chrome", "http://127.0.0.1:1", ["", "b.html"], tmp_path, threading.Event()
    )
    assert report.slow_start and report.cut_short
    assert report.lines().count("The browser was slow to start, so the page was not looked at") == 1
    assert "The time ran out" not in " ".join(report.lines())


def test_the_time_of_a_check_starts_with_the_browser_and_ends_it(monkeypatch, tmp_path):
    now, opened = [0.0], []

    @contextlib.contextmanager
    def ready(_browser, url, *_rest):
        now[0] += 50  # A slow start is not the page's time ...
        opened.append(url)
        yield SimpleNamespace(client=None)
        now[0] += 40  # ... but what is done with the page is.

    monkeypatch.setattr(site_check.pages, "open_page", ready)
    look = site_check.sweep(
        "chrome", "http://x", ["a", "b", "c"], tmp_path, threading.Event(), None, lambda: now[0], 60
    )
    assert len(opened) == 2 and look.cut_short and not look.slow_start


def test_a_browser_that_never_starts_is_waited_for_once(monkeypatch, tmp_path):
    opened = []

    def never(*_args):
        opened.append(1)
        raise site_check.Closed("no browser")

    monkeypatch.setattr(site_check.pages, "open_page", never)
    look = site_check.sweep("chrome", "http://x", ["a", "b"], tmp_path, threading.Event())
    assert opened == [1] and look.slow_start
