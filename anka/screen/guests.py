# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Guests who join the phone page of this console from a link, in the user's own network.

An invite has its own code: one use, five minutes, five wrong tries, as the phone's pairing. The
owner says yes to each guest in the terminal. A guest only looks, unless the owner gave the write
role to that invite. What a guest writes is a suggestion: it is kept as data, marked as coming from
a guest, and the owner sends it on or drops it; it is never taken as the user's own words. Guests
never see or answer the approvals of the terminal, and they cannot stop a task. All guests go when
the console ends.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

from anka.cli.language import t
from anka.screen.phone import CODE_SECONDS, MAX_WRONG_CODES, Attempt, Pairing

if TYPE_CHECKING:
    from anka.screen.phone import Pending

ROLES = ("look", "write")
MAX_GUESTS = 4
MAX_SUGGESTIONS = 20
MAX_SUGGESTION_CHARS = 2_000


class GuestError(RuntimeError):
    """A sentence for the owner about a guest step that cannot be done."""


@dataclass
class Guest:
    number: int
    role: str
    digest: (
        bytes  # The guest's cookie, as a hash: the cookie itself is kept by the guest's browser.
    )
    address: str
    added: float = field(default_factory=time.time)


@dataclass(frozen=True)
class Suggestion:
    number: int
    guest: int
    text: str


class GuestBook:
    """The invite in force, the guests who are in, and what they suggested."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self.invite: Optional[Pairing] = None
        self.invite_role = "look"
        self.invite_number = 0  # the number the guest of this invite gets: "y guest N"
        # The same limits as the phone's code; a tunnel makes both stricter (anka/screen/tunnel.py).
        self.seconds = CODE_SECONDS
        self.max_wrong = MAX_WRONG_CODES
        self.guests: List[Guest] = []
        self.suggestions: List[Suggestion] = []
        self._next = 1  # numbers of suggestions
        self._guest_no = 0  # numbers of guests

    def new_invite(self, role: str) -> str:
        if role not in ROLES:
            raise GuestError("A guest is given the role look or write")
        with self._lock:
            if len(self.guests) >= MAX_GUESTS:
                raise GuestError("Four guests are in already; remove one first")
            self.invite = Pairing(self._clock)
            self.invite.seconds = self.seconds
            self.invite.max_wrong = self.max_wrong
            self.invite_role = role
            self._guest_no += 1
            self.invite_number = self._guest_no
            code = self.invite.new_code()
        return code or ""

    def attempt(self, given: str, address: str) -> Attempt:
        with self._lock:
            invite = self.invite
        if invite is None:
            return Attempt("closed")
        return invite.attempt(given, address)

    def decide(self, yes: bool) -> Tuple[str, Optional[Guest]]:
        """The terminal's answer for the guest who waits: (outcome, the guest when let in)."""
        with self._lock:
            invite = self.invite
        pending = invite.take() if invite is not None else None
        if pending is None:
            return "none", None
        if not yes:
            pending.answer(None)
            return "declined", None
        cookie = secrets.token_urlsafe(32)
        with self._lock:
            guest = Guest(
                self.invite_number,
                self.invite_role,
                hashlib.sha256(cookie.encode("utf-8")).digest(),
                pending.address,
            )
            self._next += 1
            self.guests.append(guest)
            self.invite = None  # One use.
        pending.answer(cookie)
        return "granted", guest

    def waiting(self) -> Optional[Tuple[int, "Pending"]]:
        """The guest number and its pending answer, when a guest waits for y or n."""
        with self._lock:
            invite = self.invite
        pending = invite.pending if invite is not None else None
        return (self.invite_number, pending) if pending is not None else None

    def close_invite(self) -> bool:
        """End the invite in force; a guest who waits is kept out. Used when a tunnel starts."""
        with self._lock:
            invite, self.invite = self.invite, None
        if invite is None:
            return False
        pending = invite.take()
        if pending is not None:
            pending.answer(None)
        return True

    def expire(self, pending: "Pending") -> None:
        """The guest stopped waiting; the code is closed when its wait ran out."""
        with self._lock:
            invite = self.invite
        if invite is not None:
            invite.expire(pending)

    def role_of(self, cookie: Optional[str]) -> Optional[str]:
        if not cookie:
            return None
        digest = hashlib.sha256(cookie.encode("utf-8")).digest()
        with self._lock:
            for guest in self.guests:
                if hmac.compare_digest(digest, guest.digest):
                    return guest.role
        return None

    def guest_of(self, cookie: Optional[str]) -> Optional[Guest]:
        if not cookie:
            return None
        digest = hashlib.sha256(cookie.encode("utf-8")).digest()
        with self._lock:
            for guest in self.guests:
                if hmac.compare_digest(digest, guest.digest):
                    return guest
        return None

    def remove(self, number: int) -> bool:
        with self._lock:
            before = len(self.guests)
            self.guests = [g for g in self.guests if g.number != number]
            return len(self.guests) != before

    def suggest(self, cookie: Optional[str], text: str) -> None:
        """A write by a guest with the write role: kept as a suggestion, never acted on."""
        guest = self.guest_of(cookie)
        if guest is None or guest.role != "write":
            raise GuestError("This guest may only look")
        clean = text.strip()[:MAX_SUGGESTION_CHARS]
        if not clean:
            raise GuestError("The suggestion is empty")
        with self._lock:
            if len(self.suggestions) >= MAX_SUGGESTIONS:
                self.suggestions.pop(0)
            self.suggestions.append(Suggestion(self._next, guest.number, clean))
            self._next += 1

    def drop_suggestion(self, number: int) -> bool:
        with self._lock:
            before = len(self.suggestions)
            self.suggestions = [s for s in self.suggestions if s.number != number]
            return len(self.suggestions) != before

    def clear(self) -> None:
        """All guests go and any invite ends: when the console ends."""
        with self._lock:
            self.guests = []
            self.suggestions = []
            self.invite = None


def guest_texts() -> dict:
    """Every text the guest page shows, passed to its script as JSON: no text is typed into code."""
    return {
        "title": t("Join the Anka session"),
        "join_help": t("Type the code the owner shows you. It works once and for five minutes."),
        "join": t("Join"),
        "accepted": t("You are in. Waiting for what the page shows."),
        "refused": t("The code was not accepted."),
        "wait": t("Waiting for the owner to say yes."),
        "work": t("The work, read only. Nothing here can be changed or stopped."),
        "none": t("Nothing is running."),
        "runs": t("Runs"),
        "queue": t("Tasks"),
        "schedules": t("Repeated tasks"),
        "steps": t("Steps"),
        "waiting_col": t("Waiting"),
        "working_col": t("Working"),
        "done_col": t("Done"),
        "failed_col": t("Failed"),
        "suggest_help": t("Your words are a suggestion: the owner decides whether they go on."),
        "suggest": t("Suggest"),
        "sent": t("Sent to the owner as a suggestion."),
        "not_sent": t("Not sent."),
        "gone": t("Your access has ended. Ask the owner for a new code."),
    }


def guest_page(nonce: str, token: str) -> str:
    """The page a guest opens from the link: a code, then the work, read only.

    Only the look data is fetched (GET /api/look). Its texts reach the script as JSON, and every
    value from the server is put on the page with textContent, never as HTML.
    """
    texts = json.dumps(guest_texts(), ensure_ascii=False).replace("<", "\\u003c")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="anka-token" content="{token}">
<title>Anka</title>
</head>
<body>
<h1 id="title"></h1>
<section id="join">
<p id="join-help"></p>
<form id="join-form">
<input id="code" autocomplete="off" autocapitalize="characters" maxlength="32">
<button id="join-button" type="submit"></button>
</form>
<p id="say"></p>
</section>
<section id="work" hidden>
<p id="work-help"></p>
<div id="runs"></div>
<div id="queue"></div>
<div id="schedules"></div>
<div id="suggest" hidden>
<p id="suggest-help"></p>
<textarea id="text" maxlength="4000" rows="5"></textarea>
<button id="send" type="button"></button>
<p id="sent-say"></p>
</div>
</section>
<script nonce="{nonce}">
const T = {texts};
const token = document.querySelector('meta[name="anka-token"]').content;
const $ = (id) => document.getElementById(id);
const el = (tag, text) => {{ const e = document.createElement(tag); e.textContent = text == null ? "" : String(text); return e; }};
$("title").textContent = T.title;
$("join-help").textContent = T.join_help;
$("join-button").textContent = T.join;
$("work-help").textContent = T.work;
$("suggest-help").textContent = T.suggest_help;
$("send").textContent = T.suggest;

function showRuns(runs) {{
  const box = $("runs"); box.replaceChildren(el("h2", T.runs));
  if (!runs.length) box.append(el("p", T.none));
  for (const run of runs) {{
    box.append(el("h3", run.title), el("p", run.current || ""), el("p", run.mode + " · " + run.updated_at));
    const list = el("ol", ""); for (const step of run.plan) list.append(el("li", step.step + " (" + step.status + ")"));
    box.append(list);
  }}
}}
function showQueue(queue) {{
  const box = $("queue"); box.replaceChildren(el("h2", T.queue));
  const names = {{ waiting: T.waiting_col, working: T.working_col, done: T.done_col, failed: T.failed_col }};
  for (const key of Object.keys(names)) {{
    box.append(el("h3", names[key]));
    for (const task of queue.columns[key]) box.append(el("p", task.description + " (" + task.status + ")"));
  }}
}}
function showSchedules(items) {{
  const box = $("schedules"); box.replaceChildren(el("h2", T.schedules));
  for (const item of items) box.append(el("p", item.description + " · " + item.rule));
}}
async function refresh() {{
  const r = await fetch("/api/look", {{ cache: "no-store" }});
  if (r.status === 401) {{ $("work").hidden = true; $("join").hidden = false; $("say").textContent = T.gone; return; }}
  if (!r.ok) return;
  const data = await r.json();
  showRuns(data.runs); showQueue(data.queue); showSchedules(data.schedules);
}}
async function start() {{
  const r = await fetch("/guest/me", {{ cache: "no-store" }});
  if (!r.ok) return;
  const d = await r.json();
  $("join").hidden = true; $("work").hidden = false;
  if (d.role === "write") $("suggest").hidden = false;
  refresh(); setInterval(refresh, 5000);
}}
$("join-form").addEventListener("submit", async (e) => {{
  e.preventDefault();
  const r = await fetch("/guest/join", {{ method: "POST", headers: {{ "Content-Type": "application/json", "X-Anka-Token": token }},
    body: JSON.stringify({{ code: $("code").value }}) }});
  if (r.ok) {{ $("say").textContent = T.accepted; start(); }} else {{ $("say").textContent = T.refused; }}
}});
$("send").addEventListener("click", async () => {{
  const r = await fetch("/api/suggest", {{ method: "POST", headers: {{ "Content-Type": "application/json", "X-Anka-Token": token }},
    body: JSON.stringify({{ text: $("text").value }}) }});
  $("sent-say").textContent = r.ok ? T.sent : T.not_sent;
}});
start();
</script>
</body>
</html>
"""
