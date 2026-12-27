# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The forms mode of the site check: a form goes to this computer's server only after a yes."""

import http.server
import threading

import pytest

from anka.agent import pages, site_check

BROWSER = pages.find_browser()
needs_browser = pytest.mark.skipif(
    BROWSER is None, reason="no Chrome, Chromium or Edge installed here"
)

FORM = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body>
<h1>Notes</h1>
<form method="post" action="/api/save"><input name="note" value=""><button type="submit">Save note</button></form>
<form method="post" action="/api/send"><input name="note" value=""><button type="submit">Send</button></form>
</body></html>"""


def _serve(root, received):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            received.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@needs_browser
def test_a_form_is_sent_only_in_the_forms_mode_and_never_a_forbidden_button(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "index.html").write_text(FORM, encoding="utf-8")
    received = []
    server, base = _serve(root, received)
    try:
        plain = site_check.sweep(BROWSER, base, ["index.html"], root, threading.Event())
        assert received == []  # Asked in no words: nothing is sent.
        assert any("would send POST /api/save; not sent" in note for note in plain.notes)
        forms = site_check.sweep(BROWSER, base, ["index.html"], root, threading.Event(), forms=True)
    finally:
        server.shutdown()
        server.server_close()
    assert received == ["/api/save"]  # Only the button that is not forbidden sent its form.
    assert "Send" in forms.skipped
    assert "/api/send" not in received
