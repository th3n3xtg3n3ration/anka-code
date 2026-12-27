# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A sign-in the user makes in a takeover window counts for this conversation only, for that site only."""

from pathlib import Path

import pytest

from anka.agent import takeover


class FakeWindow:
    """A sign-in window that answers with the cookies it was given, and records that it was closed."""

    def __init__(self, cookies):
        self._cookies = cookies
        self.closed = False

    def cookies(self):
        return self._cookies

    def close(self):
        self.closed = True


def _cookie(domain, name="session", value="secret"):
    return {"name": name, "value": value, "domain": domain, "path": "/", "secure": True}


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(takeover, "WINDOWS", {})
    return tmp_path


def _give(folder: Path, host: str, cookies):
    window = FakeWindow(cookies)
    takeover.WINDOWS[str(folder)] = (window, host)
    return window, takeover.give_back(folder)


def test_the_cookies_of_the_taken_site_are_kept_in_the_conversation_only(config):
    folder = config / "conv.browse"
    folder.mkdir()
    window, answer = _give(
        folder, "shop.example", [_cookie(".shop.example"), _cookie(".other.example", "x")]
    )
    assert window.closed
    assert answer == {"host": "shop.example", "cookies": 1}  # Another site's cookie is not kept.
    url = "https://shop.example/basket"
    assert [c["value"] for c in takeover.given_cookies(folder, url)] == ["secret"]
    # Not for another site, not for another conversation, and not without a conversation.
    assert takeover.given_cookies(folder, "https://other.example/") == []
    assert takeover.given_cookies(config / "other.browse", url) == []
    assert takeover.given_cookies(None, url) == []


def test_a_window_with_no_sign_in_keeps_nothing(config):
    folder = config / "conv.browse"
    folder.mkdir()
    _, answer = _give(folder, "shop.example", [_cookie(".other.example")])
    assert answer is None
    assert not (folder / takeover.SIGN_IN).exists()


def test_a_window_that_cannot_give_its_cookies_keeps_nothing(config):
    folder = config / "conv.browse"
    folder.mkdir()

    class Broken(FakeWindow):
        def cookies(self):
            raise RuntimeError("the window is gone")

    window = Broken([])
    takeover.WINDOWS[str(folder)] = (window, "shop.example")
    assert takeover.give_back(folder) is None
    assert window.closed
