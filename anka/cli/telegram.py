# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
`anka telegram`: news about the work, and stop, from a Telegram chat of the user.

Only the one numeric account that was paired in the terminal is ever answered, and only in a
private chat. Everybody else, groups included, gets no answer at all. The answers are the same
data as `anka phone` and `anka away`; the messages that arrive are compared with a few words and
never reach a model, a shell or a file. Telegram itself can read these messages.

Security model (each rule has a test in tests/unit/test_telegram.py):
- the token is kept by CredentialManager only; it is typed hidden; it is never printed, never
  in an exception text (it is part of the URL, so errors carry no URL) and never in a file here;
- the address is fixed to api.telegram.org; redirects are not followed; the certificate is checked;
- the pairing is the one of `anka phone` (Pairing): 8 characters, 5 minutes, 5 wrong tries, works
  once, and only a `y` in the terminal lets the account in;
- updates sent before the start are dropped; an update id seen once is never handled again;
- the state file (0600) holds only the paired number and the last update id.
"""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from anka.cli import away
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.kernel.store import CANCELLED, FAILED, QUEUED, RUNNING, SUCCEEDED, TaskStore
from anka.screen.data import ScreenData
from anka.screen.phone import MAX_TASKS_READ, Pairing, _roots, _show, _stop_queue, look_payload
from anka.workspace import atomic_write, config_root

API = "https://api.telegram.org"
SERVICE = "telegram"
TOKEN_SHAPE = re.compile(r"[0-9]{5,15}:[A-Za-z0-9_-]{25,}")
POLL_SECONDS = 10  # Telegram holds the request this long; news waits for its end.
SETUP_POLL_SECONDS = 20
SETUP_RETRY_SECONDS = 5.0
ANSWER_SECONDS = 15.0
MAX_REPLY_BYTES = 256 * 1024
MAX_TEXT = 3000
MAX_BACKOFF = 60.0
NEWS_EVERY = 5.0
NEWS_LINES = 10
CONFIRM_SECONDS = 60.0
DRAIN_ROUNDS = 50
MAX_AWAY_LINES = 25
FORWARDED = (
    "forward_date",
    "forward_from",
    "forward_from_chat",
    "forward_sender_name",
    "forward_origin",
)
MAX_LINES = 10
WORDS = {
    "status": "status",
    "durum": "status",
    "away": "away",
    "yokken": "away",
    "stop": "stop",
    "dur": "stop",
    "yes": "yes",
    "evet": "yes",
    "help": "help",
    "yardım": "help",
    "yardim": "help",
    "start": "help",
}
TERMINAL_STATES = (SUCCEEDED, FAILED, CANCELLED)


class TelegramError(Exception):
    """A reason in words the terminal can show. It never contains the token or a URL."""


class Conflict(TelegramError):
    """Another program asks for the messages with this token (409)."""


class Refused(TelegramError):
    """Telegram asks to wait (429), for `retry_after` seconds."""

    def __init__(self, text: str, retry_after: float) -> None:
        super().__init__(text)
        self.retry_after = retry_after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str):
        return None  # A redirect is a refusal here, never a second address.


class Bot:
    """The few Bot API calls Anka makes. ``base`` is for tests only: a fake server on loopback."""

    def __init__(self, token: str, base: str = API, local_test: bool = False) -> None:
        if base != API and not (local_test and base.startswith("http://127.0.0.1:")):
            raise ValueError("the address of the Telegram API is fixed")
        self._token = token
        self._base = base
        handlers: List[Any] = [_NoRedirect()]
        if local_test:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def _call(self, method: str, params: Dict[str, Any], seconds: float) -> Any:
        url = f"{self._base}/bot{self._token}/{method}"
        try:
            # Inside the try: a malformed token makes the URL invalid, and its error text has it.
            request = urllib.request.Request(
                url,
                data=json.dumps(params).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            try:
                with self._opener.open(request, timeout=seconds) as response:
                    status, raw = response.status, response.read(MAX_REPLY_BYTES)
            except urllib.error.HTTPError as exc:
                status, raw = exc.code, exc.read(MAX_REPLY_BYTES)
        except (OSError, ValueError, http.client.HTTPException):
            # The reason text of these errors can hold the URL, so it is not shown.
            raise TelegramError(t("Telegram cannot be reached")) from None
        try:
            data_back = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            data_back = {}
        if not isinstance(data_back, dict):
            data_back = {}
        if status == 200 and data_back.get("ok") is True:
            return data_back.get("result")
        if status == 409:
            raise Conflict(
                t("Another program asks Telegram for messages with this token. Stop it first.")
            )
        if status == 429:
            parameters = data_back.get("parameters")
            wait = parameters.get("retry_after") if isinstance(parameters, dict) else None
            seconds_wait = float(wait) if isinstance(wait, (int, float)) and wait > 0 else 5.0
            raise Refused(t("Telegram asks to wait"), seconds_wait)
        if status in (401, 404):
            raise TelegramError(t("Telegram does not accept this token"))
        raise TelegramError(t("Telegram refused the request ({status})", status=status))

    def get_me(self) -> Dict[str, Any]:
        found = self._call("getMe", {}, ANSWER_SECONDS)
        return found if isinstance(found, dict) else {}

    def get_updates(self, offset: int, seconds: int) -> List[Dict[str, Any]]:
        params = {"offset": offset, "timeout": seconds, "allowed_updates": ["message"]}
        found = self._call("getUpdates", params, seconds + ANSWER_SECONDS)
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    def send(self, chat_id: int, text: str) -> None:
        # Plain text only: no markup is read from what is sent.
        params = {"chat_id": chat_id, "text": text[:MAX_TEXT], "disable_web_page_preview": True}
        self._call("sendMessage", params, ANSWER_SECONDS)


def default_bot(token: str) -> Bot:
    return Bot(token)


# Messages ---------------------------------------------------------------------


@dataclass(frozen=True)
class Incoming:
    update_id: int
    chat_id: int
    user_id: int
    text: str
    name: str = ""


def _clean(value: Any, limit: int) -> str:
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return " ".join(text.split())[:limit]


def read_incoming(update: Dict[str, Any]) -> Optional[Incoming]:
    """A private text message, or None: groups, edits, forwards and other updates are not read."""
    message = update.get("message")
    if not isinstance(message, dict) or any(key in message for key in FORWARDED):
        return None
    chat = message.get("chat")
    sender = message.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return None
    if chat.get("type") != "private":
        return None
    try:
        update_id, chat_id, user_id = (
            int(update["update_id"]),
            int(chat["id"]),
            int(sender["id"]),
        )
    except (KeyError, TypeError, ValueError):
        return None
    if chat_id != user_id:
        return None
    text = message.get("text")
    name = _clean(sender.get("first_name") or sender.get("username"), 40)
    return Incoming(update_id, chat_id, user_id, text if isinstance(text, str) else "", name)


def command_of(text: str) -> str:
    """status, away, stop, yes, help, or "" for anything else. Nothing else is ever run."""
    words = " ".join(text.strip().lower().split())
    if words.startswith("/"):
        words = words[1:].split("@", 1)[0]
    return WORDS.get(words, "")


# State ------------------------------------------------------------------------


@dataclass
class State:
    user_id: int = 0
    last_update: int = 0


def state_path() -> Path:
    return config_root() / "telegram" / "state.json"


def load_state(path: Path) -> State:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return State()
    if not isinstance(data, dict):
        return State()
    user, last = data.get("user_id"), data.get("last_update")
    return State(
        user if isinstance(user, int) and not isinstance(user, bool) else 0,
        last if isinstance(last, int) and not isinstance(last, bool) else 0,
    )


def save_state(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    body = {"user_id": state.user_id, "last_update": state.last_update}
    atomic_write(path, json.dumps(body).encode("utf-8"))


def drain(bot: Bot, state: State) -> None:
    """Drop every update that was sent before this start."""
    for _ in range(DRAIN_ROUNDS):
        updates = bot.get_updates(state.last_update + 1, 0)
        if not updates:
            return
        state.last_update = max(int(item.get("update_id", 0)) for item in updates)


def start_drain(
    bot: Bot, state: State, echo: Callable[[str], None], sleep: Callable[[float], None]
) -> bool:
    """drain, waiting when Telegram asks; False when Telegram cannot be asked (said to the terminal)."""
    while True:
        try:
            drain(bot, state)
            return True
        except Refused as exc:
            sleep(exc.retry_after)
        except TelegramError as exc:
            echo(str(exc))
            return False


# Answers ----------------------------------------------------------------------


def _tasks_path() -> Path:
    return config_root() / "tasks.db"


def _active(workspace: Path) -> List[Any]:
    path = _tasks_path()
    if not path.is_file():
        return []
    try:
        rows = TaskStore(path).list(workspace, limit=MAX_TASKS_READ)
    except (sqlite3.Error, OSError, ValueError, KeyError):
        return []
    return [row for row in rows if row.status in (QUEUED, RUNNING)]


def status_text(workspace: Path) -> str:
    payload = look_payload(ScreenData(workspace), workspace, _tasks_path())
    lines: List[str] = []
    for run in payload["runs"]:
        line = t("Running: {title}", title=run["title"])
        if run["current"]:
            line += f" · {run['current']}"
        lines.append(line)
        waiting = run.get("waiting")
        if isinstance(waiting, dict) and waiting.get("text"):
            lines.append(t("Waits for you: {text}", text=waiting["text"]))
    if not payload["queue"]["available"]:
        lines.append(t("The queue cannot be read."))
    columns = payload["queue"]["columns"]
    if not lines and not any(columns.values()):
        return t("Nothing runs and nothing waits.")
    counts = {name: len(columns[name]) for name in ("waiting", "working", "done", "failed")}
    lines.append(
        t(
            "Queue: {waiting} waiting, {working} working, {done} done, {failed} failed.",
            **counts,
        )
    )
    return "\n".join(lines[:MAX_LINES])


def _no_paths(line: str) -> str:
    """Words with a slash or a backslash are folders or files: they are not sent."""
    words = [t("a path") if ("/" in word or "\\" in word) else word for word in line.split()]
    return " ".join(words)


def away_text(workspace: Path) -> str:
    since = away.visit_since(workspace)
    found = away.lines(away.gather(workspace, since), since)
    roots = _roots(workspace)
    shown = [_show(_no_paths(line), 300, roots) for line in found[:MAX_AWAY_LINES]]
    return "\n".join(shown) if shown else t("Nothing new since your last visit.")


def help_text() -> str:
    return t(
        "Send status (what runs and waits), away (since your last visit), "
        "or stop (then yes to confirm: stops the queued and running tasks of this project). "
        "Anka takes no new tasks and no answers here."
    )


class Desk:
    """Answers the few words of the paired account. It starts or allows nothing."""

    def __init__(
        self,
        workspace: Path,
        clock: Callable[[], float] = time.monotonic,
        announce: Callable[[str], None] = lambda line: None,
    ) -> None:
        self.workspace = workspace
        self._clock = clock
        self._announce = announce
        self._confirm_until = 0.0

    def answer(self, text: str) -> str:
        command = command_of(text)
        if command != "yes":
            self._confirm_until = 0.0  # Only a yes right after the question stops anything.
        try:
            if command == "status":
                reply = status_text(self.workspace)
            elif command == "away":
                reply = away_text(self.workspace)
            elif command == "stop":
                reply = self._ask_stop()
            elif command == "yes":
                reply = self._stop_now()
            else:
                reply = help_text()
        except Exception:  # Nothing of the data is shown when it breaks; the terminal is told.
            self._announce(t("Telegram: a question could not be answered"))
            return t("Anka could not read its data just now.")
        if command:
            when = time.strftime("%H:%M:%S")
            self._announce(t("{time} Telegram: {word} answered", time=when, word=command))
        return reply

    def _store(self) -> Optional[TaskStore]:
        path = _tasks_path()
        return TaskStore(path) if path.is_file() else None

    def _ask_stop(self) -> str:
        count = len(_active(self.workspace))
        if count == 0:
            self._confirm_until = 0.0
            return t("Nothing is queued or running in this project.")
        self._confirm_until = self._clock() + CONFIRM_SECONDS
        return t(
            "Send yes within a minute to stop {count} task(s) in this project. "
            "Anything else keeps them running.",
            count=count,
        )

    def _stop_now(self) -> str:
        if self._clock() > self._confirm_until:
            return help_text()
        self._confirm_until = 0.0
        store = self._store()
        stopped = _stop_queue(store, self.workspace)[1] if store is not None else []
        self._announce(t("Telegram stopped {count} task(s)", count=len(stopped)))
        return t("Stopped {count} task(s).", count=len(stopped))


# News -------------------------------------------------------------------------


@dataclass
class _Seen:
    # Finished tasks by id: (status, description, test result); and the runs that wait for you.
    tasks: Dict[str, Tuple[str, str, str]] = field(default_factory=dict)
    waiting: Set[str] = field(default_factory=set)


class News:
    """Tells the paired account what ended or waits since the start, grouped, at most every 5 s."""

    def __init__(self, workspace: Path, clock: Callable[[], float] = time.monotonic) -> None:
        self.workspace = workspace
        self._clock = clock
        self._seen: Optional[_Seen] = None
        self._held: List[str] = []
        self._last = -NEWS_EVERY

    def _snapshot(self) -> _Seen:
        payload = look_payload(ScreenData(self.workspace), self.workspace, _tasks_path())
        seen = _Seen()
        for column in ("done", "failed"):
            for task in payload["queue"]["columns"][column]:
                if task["status"] in TERMINAL_STATES:
                    seen.tasks[task["id"]] = (task["status"], task["description"], task["test"])
        for run in payload["runs"]:
            if isinstance(run.get("waiting"), dict) and run["waiting"].get("text"):
                seen.waiting.add(run["waiting"]["text"])
        return seen

    def _lines(self, now: _Seen, before: _Seen) -> List[str]:
        lines = []
        for key, (status, name, tests) in now.tasks.items():
            if key in before.tasks:
                continue
            if status == SUCCEEDED:
                verdict = {"passed": t("tests passed"), "failed": t("tests failed")}.get(
                    tests, t("no test ran")
                )
                lines.append(t("Finished: {task}. {verdict}.", task=name, verdict=verdict))
            elif status == FAILED:
                lines.append(t("Failed: {task}.", task=name))
            else:
                lines.append(t("Stopped: {task}.", task=name))
        for text in sorted(now.waiting - before.waiting):
            lines.append(t("Waits for you: {text}", text=text))
        return lines

    def tick(self) -> Optional[str]:
        """The grouped news for one message, or None. The first call only takes the start."""
        try:
            now = self._snapshot()
        except Exception:  # A busy or damaged store; the next look may work.
            return None
        if self._seen is None:
            self._seen = now
            return None
        self._held += self._lines(now, self._seen)
        self._seen = now
        if not self._held or self._clock() - self._last < NEWS_EVERY:
            return None
        self._last = self._clock()
        text = "\n".join(self._held[:NEWS_LINES])
        self._held = self._held[NEWS_LINES:]
        return text

    def hold(self, text: str) -> None:
        """A message that could not be sent is kept for the next one."""
        self._held = text.split("\n") + self._held


# The pairing in the terminal ----------------------------------------------------


def run_setup(
    echo: Callable[[str], None],
    secret: Callable[[], str],
    confirm: Callable[[str], bool],
    bot_factory: Callable[[str], Bot] = default_bot,
    clock: Callable[[], float] = time.monotonic,
    should_stop: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Ask for the token, show a code, and pair the account that sends it back. 0 when paired."""
    for line in (
        t("1. Open Telegram and write to @BotFather."),
        t("2. Send /newbot and answer the questions. BotFather gives you a token."),
        t("3. Paste the token here. Nothing is shown while you type it."),
        t(
            "4. Send the code that this terminal shows to your new bot. Only that account is answered."
        ),
    ):
        echo(line)
    token = secret().strip()
    if not TOKEN_SHAPE.fullmatch(token):
        echo(t("This is not a token from BotFather. Nothing was saved."))
        return 1
    bot = bot_factory(token)
    try:
        me = bot.get_me()
    except TelegramError as exc:
        echo(str(exc))
        return 1
    CredentialManager().set_key(SERVICE, token)
    echo(t("Connected to the bot @{name}.", name=_clean(me.get("username"), 60)))
    state = State()
    path = state_path()
    if not start_drain(bot, state, echo, sleep):
        return 1
    pairing = Pairing(clock)
    echo(t("Send this code to your bot: {code}", code=pairing.code))
    echo(t("It works once, for 5 minutes and for 5 wrong tries."))
    while not should_stop():
        pairing.lapse()
        if pairing.notice:  # Five minutes passed, or five wrong tries: a new code at once.
            echo(t("The code is no longer valid. A new one: {code}", code=pairing.new_code()))
        try:
            updates = bot.get_updates(state.last_update + 1, SETUP_POLL_SECONDS)
        except TelegramError as exc:  # Waits and asks again; the code stays the same.
            echo(str(exc))
            sleep(exc.retry_after if isinstance(exc, Refused) else SETUP_RETRY_SECONDS)
            continue
        for update in updates:
            state.last_update = max(state.last_update, int(update.get("update_id", 0)))
            incoming = read_incoming(update)
            if incoming is None:
                continue
            attempt = pairing.attempt(incoming.text, str(incoming.user_id))
            if attempt.status != "ok":
                continue  # A stranger gets no answer, whatever was sent.
            pairing.take()
            echo(
                t(
                    "{name} sent the code. Number: {number}.",
                    name=incoming.name or t("no name"),
                    number=incoming.user_id,
                )
            )
            if not confirm(t("Let this account in?")):
                echo(t("Refused. A new code: {code}", code=pairing.new_code()))
                continue
            state.user_id = incoming.user_id
            save_state(path, state)
            try:
                bot.send(incoming.chat_id, t("Connected. Send help to see what you can ask."))
            except TelegramError:
                pass
            echo(t("Paired. Anka answers only this number."))
            return 0
        save_state(path, state)
    return 1


def run_bot(
    workspace: Path,
    echo: Callable[[str], None],
    bot_factory: Callable[[str], Bot] = default_bot,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    should_stop: Callable[[], bool] = lambda: False,
) -> int:
    """Answer the paired account and send the news until Ctrl+C. Returns 0, or 1 when not set up."""
    token = CredentialManager().get_key(SERVICE)
    path = state_path()
    state = load_state(path)
    if not token or not state.user_id:
        echo(t("Telegram is not set up. Run: anka telegram setup"))
        return 1
    bot = bot_factory(token)
    try:
        me = bot.get_me()
    except TelegramError as exc:
        echo(str(exc))
        return 1
    if not start_drain(bot, state, echo, sleep):
        return 1
    save_state(path, state)
    echo(
        t(
            "Telegram itself can read these messages. Anka answers only @{name}.",
            name=_clean(me.get("username"), 60),
        )
    )
    desk = Desk(workspace, clock, echo)
    news = News(workspace, clock)
    news.tick()
    failures = 0
    while not should_stop():
        try:
            updates = bot.get_updates(state.last_update + 1, POLL_SECONDS)
            failures = 0
        except Refused as exc:
            sleep(exc.retry_after)
            continue
        except TelegramError as exc:
            failures += 1
            if failures == 1:  # Said once for a row of failures, not for each retry.
                echo(str(exc))
            sleep(min(MAX_BACKOFF, 2.0**failures))
            continue
        for update in sorted(updates, key=lambda item: int(item.get("update_id", 0))):
            uid = int(update.get("update_id", 0))
            if uid <= state.last_update:
                continue  # Seen already: a duplicate is never answered twice.
            state.last_update = uid
            save_state(path, state)
            incoming = read_incoming(update)
            if incoming is None or incoming.user_id != state.user_id:
                continue
            reply = desk.answer(incoming.text)
            _send(bot, incoming.chat_id, reply, echo)
        due = news.tick()
        if due is not None:
            try:
                bot.send(state.user_id, due)
            except Refused as exc:
                news.hold(due)
                sleep(exc.retry_after)
            except TelegramError:
                news.hold(due)
    return 0


def _send(bot: Bot, chat_id: int, text: str, echo: Callable[[str], None]) -> None:
    try:
        bot.send(chat_id, text)
    except TelegramError:
        echo(t("Telegram did not take an answer; the next message is answered."))


def turn_off(echo: Callable[[str], None]) -> int:
    CredentialManager().delete_key(SERVICE)
    state_path().unlink(missing_ok=True)
    echo(t("Telegram is off: the token and the pairing are deleted."))
    return 0


def main(
    action: str,
    workspace: Path,
    echo: Callable[[str], None],
    secret: Callable[[], str],
    confirm: Callable[[str], bool],
    bot_factory: Callable[[str], Bot] = default_bot,
    should_stop: Callable[[], bool] = lambda: False,
) -> int:
    if action == "off":
        return turn_off(echo)
    if action == "setup":
        if run_setup(echo, secret, confirm, bot_factory, should_stop=should_stop) != 0:
            return 1
    return run_bot(workspace, echo, bot_factory, should_stop=should_stop)
