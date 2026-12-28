# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The page that use_page keeps open between calls, until it is closed.

A call with a path opens a page; a call without one goes on in the same page, and an open question
waits for the next call's answer. The page ends at the end of the conversation, at Esc or a cancel,
after ten minutes without a call, and when the user says to close the page. Its profile (cookies,
passwords) is removed with it.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from anka.agent import pages

# Ten minutes without a call; a call in progress is never ended by this.
IDLE_LIMIT = 600.0


class PageSession:
    """One browser page, kept for a conversation. Calls run one at a time."""

    def __init__(self, browser: str, inside: Callable[[Path], bool]) -> None:
        self.browser = browser
        self.inside = inside
        self.idle_limit = IDLE_LIMIT
        self.address = ""  # The address the kept page was opened at.
        # Shared with the browser's connection: setting it ends a wait of a call in progress.
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self._shown: Optional[pages.Browser] = None
        self.result: Optional[pages.Look] = None
        self._busy = False
        self._last = time.monotonic()
        self._timer: Optional[threading.Timer] = None

    @property
    def page(self) -> Optional[pages.Page]:
        shown = self._shown
        return shown.page if shown is not None else None

    @property
    def open(self) -> bool:
        return self._shown is not None

    def open_page(self, url: str, width: int, places: Iterable[str] = ()) -> pages.Page:
        """Open a page at ``url``; a page kept before is closed first."""
        self.close()
        with self._lock:
            self.stop.clear()
            self.result = pages.Look()
            self.address = url
        shown = pages.start_browser(
            self.browser, url, width, self.inside, self.stop, self.result, places
        )
        with self._lock:
            self._shown = shown
        return shown.page

    def begin(self) -> None:
        """A call starts: the idle timer does not end the page while it runs."""
        with self._lock:
            self._busy = True
            self._last = time.monotonic()
            self._cancel_timer()
            self.stop.clear()

    def finish(self) -> None:
        """A call ends: the idle time starts now."""
        with self._lock:
            self._busy = False
            self._last = time.monotonic()
            if self._shown is not None:
                self._arm(self.idle_limit)

    def close(self) -> None:
        """End the page now. Closing twice is fine; a call in progress stops."""
        with self._lock:
            shown, self._shown = self._shown, None
            self.stop.set()
            self._cancel_timer()
        if shown is not None:
            shown.close()

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    def _arm(self, delay: float) -> None:
        self._cancel_timer()
        self._timer = threading.Timer(delay, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self) -> None:
        with self._lock:
            self._timer = None
            if self._shown is None or self._busy:
                return
            left = self._last + self.idle_limit - time.monotonic()
            if left > 0:
                self._arm(left)
                return
        self.close()
