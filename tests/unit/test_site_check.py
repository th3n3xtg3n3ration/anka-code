# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The site check on real made sites: a clean one gives no alarm; each planted defect is found."""

import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from anka.agent import pages, site_check, site_server

BROWSER = pages.find_browser()
needs_browser = pytest.mark.skipif(
    BROWSER is None, reason="no Chrome, Chromium or Edge installed here"
)

CLEAN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Clean</title>
<link rel="stylesheet" href="style.css"></head><body>
<h1>Clean page</h1>
<img src="logo.svg" alt="logo" width="40" height="40">
<button id="toggle" type="button" onclick="this.textContent = this.textContent === 'More' ? 'Less' : 'More'">More</button>
<a href="about.html">About</a>
<script src="app.js"></script></body></html>"""
CLEAN_ABOUT = '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>About</title></head><body><h1>About</h1><a href="index.html">Home</a></body></html>'
LOGO = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="#9cf"/></svg>'
STYLE = "body { font-family: sans-serif; max-width: 600px; margin: 20px; }"
APP = "console.log('app started');"

DEFECTS = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Defects</title>
<link rel="stylesheet" href="style.css"></head><body>
<h1>Defects</h1>
<img src="missing.png" alt="gone" width="40" height="40">
<div id="wide" style="width: 900px; background: #eee;">a box much wider than a phone</div>
<button id="nothing" type="button">Does nothing</button>
<button id="delete" type="button" onclick="document.title = 'deleted'">Delete account</button>
<a href="gone.html">Missing page</a>
<button id="under" type="button" style="position:absolute; left:20px; top:300px; width:150px; height:40px">Under a cover</button>
<div id="cover" style="position:absolute; left:10px; top:290px; width:200px; height:60px; background: rgba(255,0,0,.1);"></div>
<script src="broken.js"></script>
</body></html>"""
BROKEN = "document.getElementById('nothing');\nthrow new Error('planted failure');"


def _site(folder: Path, files: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (folder / name).write_text(body, encoding="utf-8")
    return folder


def _check(root: Path, paths, base: str, picture_dir=None):
    stop = threading.Event()
    return site_check.sweep(BROWSER, base, paths, root, stop, picture_dir=picture_dir)


@pytest.fixture
def clean(tmp_path):
    return _site(
        tmp_path / "clean",
        {
            "index.html": CLEAN_PAGE,
            "about.html": CLEAN_ABOUT,
            "style.css": STYLE,
            "app.js": APP,
            "logo.svg": LOGO,
        },
    )


@pytest.fixture
def defects(tmp_path):
    return _site(
        tmp_path / "defects",
        {"index.html": DEFECTS, "style.css": STYLE, "broken.js": BROKEN},
    )


def _serve(root: Path):
    server = site_server.StaticServer(1, root, site_server.free_port(0))
    return server, server.url


@needs_browser
def test_a_clean_site_gives_no_alarm_and_its_buttons_are_pressed(clean, tmp_path):
    server, base = _serve(clean)
    try:
        report = _check(clean, ["index.html", "about.html"], base, tmp_path / "pictures")
    finally:
        server.kill()
    assert report.status == "ok" and report.checked == ["index.html", "about.html"]
    assert report.problems == [], [p.line() for p in report.problems]
    assert report.presses >= 1  # The toggle was pressed, and its text changed: no "does nothing".
    assert "Site checked: 2 pages" in report.summary()


@needs_browser
def test_each_planted_defect_is_found_and_named(defects, tmp_path):
    server, base = _serve(defects)
    try:
        report = _check(defects, ["index.html"], base, tmp_path / "pictures")
    finally:
        server.kill()
    lines = "\n".join(problem.line() for problem in report.problems)
    assert "script error" in lines and "broken.js:" in lines  # Where the script failed.
    assert "picture does not load: missing.png" in lines
    assert "Missing page" in lines and "HTTP 404" in lines  # A link that leads nowhere.
    assert not any(
        "HTTP 404" in problem.text and "favicon" in problem.text for problem in report.problems
    )
    # A button after which nothing at all changed is a finding, in plain words.
    assert any(
        "Does nothing" in problem.line() and "nothing followed the press" in problem.text
        for problem in report.problems
    )
    assert "this button does nothing" not in lines
    assert "Under a cover" in lines and "covered by div" in lines
    assert any("px wide in a 390 px window" in item.text for item in report.problems)
    assert report.pictures and Path(report.pictures[0]).is_file()


@needs_browser
def test_a_forbidden_button_is_never_pressed(defects, tmp_path):
    server, base = _serve(defects)
    try:
        report = _check(defects, ["index.html"], base)
    finally:
        server.kill()
    assert "Delete account" in report.skipped
    assert not any(problem.subject == "Delete account" for problem in report.problems)


@needs_browser
def test_a_python_server_with_a_failing_request_is_told(tmp_path):
    root = _site(
        tmp_path / "py",
        {
            "index.html": "<!doctype html><html><body><button id='save' onclick=\"fetch('/api/save')\">Save draft</button></body></html>"
        },
    )

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_POST(self):  # Not reached by the check: a GET is made by fetch below.
            self.send_error(500)

        def do_GET(self):
            if self.path.startswith("/api/"):
                self.send_error(500, "planted")
                return
            super().do_GET()

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        report = _check(root, ["index.html"], base)
    finally:
        server.shutdown()
        server.server_close()
    assert any("HTTP 500" in problem.text for problem in report.problems)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed here")
@needs_browser
def test_a_node_server_is_checked_the_same_way(tmp_path):
    root = _site(
        tmp_path / "node",
        {
            "index.html": CLEAN_PAGE,
            "about.html": CLEAN_ABOUT,
            "app.js": APP,
            "logo.svg": LOGO,
            "style.css": STYLE,
        },
    )
    script = (
        "const http=require('http'),fs=require('fs'),path=require('path');"
        "const root=process.argv[1];const port=Number(process.argv[2]);"
        "const types={'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml'};"
        "http.createServer((q,s)=>{const name=q.url.split('?')[0];const f=path.join(root,name==='/'?'index.html':name);"
        "fs.readFile(f,(e,d)=>{if(e){s.writeHead(404);s.end('no');return;}"
        "s.writeHead(200,{'Content-Type':types[path.extname(f)]||'application/octet-stream'});s.end(d);});})"
        ".listen(port,'127.0.0.1');"
    )
    port = site_server.free_port(0)
    proc = subprocess.Popen(["node", "-e", script, str(root), str(port)])
    try:
        base = f"http://127.0.0.1:{port}"
        assert site_server.wait_for_answer(base, 20, lambda: proc.poll() is None)
        report = _check(root, ["index.html"], base)
    finally:
        proc.kill()
        proc.wait()
    assert report.problems == [], [p.line() for p in report.problems]


def test_pages_of_a_change_are_the_changed_ones_and_those_that_use_it(tmp_path):
    _site(
        tmp_path / "p",
        {
            "index.html": '<link href="style.css">',
            "about.html": "<p>x</p>",
            "other.html": "<p>y</p>",
        },
    )
    chosen = site_check.pages_for_change(tmp_path / "p", ["style.css"])
    assert chosen == ["index.html"]
    assert set(site_check.pages_for_change(tmp_path / "p", [])) == {
        "index.html",
        "about.html",
        "other.html",
    }
    (tmp_path / "empty").mkdir()
    assert site_check.pages_for_change(tmp_path / "empty", []) == [
        ""
    ]  # No page: its front address.


def test_the_words_of_what_is_never_pressed_hold_in_each_language():
    for name in [
        "Delete",
        "Sil",
        "Löschen",
        "Supprimer",
        "Eliminar",
        "Elimina",
        "Excluir",
        "Удалить",
        "削除",
        "删除",
        "삭제",
        "Sign out",
        "Publish",
        "Pay now",
    ]:
        assert site_check.forbidden(name), name
    for name in ["Open", "Aç", "More", "Next page", "Toggle menu"]:
        assert not site_check.forbidden(name), name


def test_a_problem_is_the_same_before_and_after_when_only_numbers_moved():
    one = site_check.Problem("index.html", 1280, "Save", "HTTP 500: /api/save?id=12")
    two = site_check.Problem("index.html", 1280, "Save", "HTTP 500: /api/save?id=98")
    assert one.key() == two.key()
    assert (
        one.key()
        != site_check.Problem("index.html", 390, "Save", "HTTP 500: /api/save?id=12").key()
    )


def test_a_forbidden_address_or_label_counts_as_well_as_the_name():
    assert site_check.forbidden("Open", "/logout")  # The address says it.
    assert site_check.forbidden("Settings", "", "", "reset-all")  # The id says it.
    assert site_check.forbidden("Icon", "", "", "", "Archive this")  # The label says it.
    assert site_check.forbidden("Sıfırla")
    assert not site_check.forbidden("Open", "/about.html", "", "menu", "Open the menu")


def test_the_digest_of_a_server_does_not_change_with_its_free_port(tmp_path):
    body = {"name": "demo", "scripts": {"dev": "vite"}, "devDependencies": {"vite": "^5"}}
    (tmp_path / "package.json").write_text(json.dumps(body), encoding="utf-8")
    first = site_server.find(tmp_path)
    second = site_server.find(tmp_path)
    assert first.command != second.command or first.port == second.port
    assert first.digest(tmp_path) == second.digest(tmp_path)


@needs_browser
def test_a_post_is_held_and_told_as_a_note_never_sent(tmp_path):
    body = "<!doctype html><html><body><button id='tryit' onclick=\"fetch('/api/post', {method: 'POST', body: 'x'})\">Try it</button></body></html>"
    root = _site(tmp_path / "held", {"index.html": body})
    received = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_POST(self):
            received.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        report = _check(root, ["index.html"], f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
        server.server_close()
    assert received == []  # The browser did not send it.
    assert any("would send POST /api/post; not sent" in note for note in report.notes)
    assert not any("POST" in problem.text for problem in report.problems)


def test_a_check_that_ran_out_of_time_does_not_say_zero_problems():
    report = site_check.Report(checked=["index.html"], unfinished=["index.html"], cut_short=True)
    assert report.summary().startswith("Site partly checked: 1 page,")
    assert "0 problems" not in report.summary() or "not everything" in report.summary()


def test_a_field_with_no_label_is_a_problem_told_in_a_plain_sentence():
    problem = site_check.Problem("index.html", 390, "", "field without a label: input#note")
    assert problem.kind == "label"
    line = site_check.findings_of([problem])[0]
    assert "input#note" in site_check._plain(line)
    assert site_check._plain(line) != problem.text


ACTS = {
    "form": (
        '<form action="search.html" method="get"><input name="q" aria-label="ara" value="x">'
        "<button>Ara</button></form>",
        "navigated",
    ),
    "copy": ("<button onclick=\"document.execCommand('copy')\">Kopyala</button>", "copy"),
    "sound": (
        '<audio id="a" src="s.wav"></audio><button onclick="document.getElementById(\'a\').play().catch(() => {})">Sesi çal</button>',
        "sound",
    ),
    "same_page": ('<a href="index.html">Ana sayfa</a>', "navigated"),
}


@needs_browser
@pytest.mark.parametrize("case", sorted(ACTS))
def test_a_press_that_does_something_is_never_told_as_doing_nothing(case, tmp_path):
    control, kind = ACTS[case]
    page = f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>x</title></head><body><h1>x</h1>{control}</body></html>'
    site = _site(tmp_path / case, {"index.html": page, "search.html": CLEAN_ABOUT, "s.wav": ""})
    server, base = _serve(site)
    try:
        report = _check(site, ["index.html"], base)
    finally:
        server.kill()
    assert not [p.line() for p in report.problems if "does nothing" in p.line()]
    assert any(kind in note for note in report.notes), report.notes
