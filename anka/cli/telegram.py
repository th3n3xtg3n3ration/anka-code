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
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from anka.cli import away
from anka.cli.chat_news import News, _tasks_path, active_tasks, quiet_check  # noqa: F401
from anka.cli.chat_outbox import Outbox
from anka.cli.chat_rules import MAX_TEXT, WORDS, clean, command_of  # noqa: F401 (shared rules)
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.kernel.store import TaskStore
from anka.screen.data import ScreenData
from anka.screen.phone import Pairing, _roots, _show, _stop_queue, look_payload
from anka.workspace import atomic_write, config_root

API = "https://api.telegram.org"
SERVICE = "telegram"
TOKEN_SHAPE = re.compile(r"[0-9]{5,15}:[A-Za-z0-9_-]{25,}")
POLL_SECONDS = 10  # Telegram holds the request this long; news waits for its end.
SETUP_POLL_SECONDS = 20
SETUP_RETRY_SECONDS = 5.0
ANSWER_SECONDS = 15.0
MAX_REPLY_BYTES = 256 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024  # The most Telegram gives a bot for a file.
MAX_BACKOFF = 60.0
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


class TelegramError(Exception):
    """A reason in words the terminal can show. It never contains the token or a URL. `status` is
    Telegram's answer code; `not_sent` is set when the connection was refused (see chat_outbox)."""

    def __init__(self, text: str = "", status: int = 0, not_sent: bool = False) -> None:
        super().__init__(text)
        self.status = status
        self.not_sent = not_sent


class Conflict(TelegramError):
    """Another program asks for the messages with this token (409)."""


class Refused(TelegramError):
    """Telegram asks to wait (429), for `retry_after` seconds."""

    def __init__(self, text: str, retry_after: float) -> None:
        super().__init__(text, status=429, not_sent=True)  # Asked to wait: nothing was taken.
        self.retry_after = retry_after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str):
        return None  # A redirect is a refusal here, never a second address.


class Bot:
    """The few Bot API calls Anka makes. ``base`` is for tests only: a fake server on loopback."""

    def __init__(self, token: str, base: str = API, local_test: bool = False) -> None:
        if base != API and not (local_test and base.startswith("http://127.0.0.1:")):
            raise ValueError(t("the address of the Telegram API is fixed"))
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
        except (OSError, ValueError, http.client.HTTPException) as exc:
            # The reason text of these errors can hold the URL, so it is not shown.
            from anka.cli.chat_outbox import never_connected

            raise TelegramError(
                t("Telegram cannot be reached"), not_sent=never_connected(exc)
            ) from None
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
        raise TelegramError(t("Telegram refused the request ({status})", status=status), status)

    def get_me(self) -> Dict[str, Any]:
        found = self._call("getMe", {}, ANSWER_SECONDS)
        return found if isinstance(found, dict) else {}

    def get_updates(self, offset: int, seconds: int) -> List[Dict[str, Any]]:
        params = {"offset": offset, "timeout": seconds, "allowed_updates": ["message"]}
        found = self._call("getUpdates", params, seconds + ANSWER_SECONDS)
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    def fetch_file(self, file_id: str, size: int) -> bytes:
        """One file of a message, at most 20 MB. The download address holds the token, so no error
        here shows it or the address."""
        if int(size or 0) > MAX_FILE_BYTES:
            raise TelegramError(t("The file is bigger than 20 MB."))
        info = self._call("getFile", {"file_id": file_id}, ANSWER_SECONDS)
        path = info.get("file_path") if isinstance(info, dict) else None
        if not isinstance(path, str) or not path or path.startswith("/") or ".." in path:
            raise TelegramError(t("The file could not be fetched."))
        url = f"{self._base}/file/bot{self._token}/{path}"
        try:
            with self._opener.open(urllib.request.Request(url), timeout=ANSWER_SECONDS) as reply:
                data = reply.read(MAX_FILE_BYTES + 1)
        except (OSError, ValueError, http.client.HTTPException):
            raise TelegramError(t("The file could not be fetched.")) from None
        if len(data) > MAX_FILE_BYTES:
            raise TelegramError(t("The file is bigger than 20 MB."))
        return data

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
    group: bool = (
        False  # A group or supergroup: only a named member, and only when it is mentioned.
    )
    mention: bool = False
    attachments: Tuple[Any, ...] = ()  # The file of a message, or its largest picture.


GROUP_TYPES = ("group", "supergroup")


def _mentions(message: Dict[str, Any], bot_name: str) -> bool:
    """Whether a message names the bot: @name, or a command written for it (/status@name)."""
    text = message.get("text") if isinstance(message.get("text"), str) else ""
    for entity in message.get("entities") or []:
        if not isinstance(entity, dict):
            continue
        kind = entity.get("type")
        try:
            start, size = int(entity.get("offset", 0)), int(entity.get("length", 0))
        except (TypeError, ValueError):
            continue
        piece = text[start : start + size].lower()
        if kind == "mention" and bot_name and piece == "@" + bot_name.lower():
            return True
        if kind == "bot_command" and bot_name and piece.endswith("@" + bot_name.lower()):
            return True
    return False


def read_incoming(update: Dict[str, Any], bot_name: str = "") -> Optional[Incoming]:
    """A text message from the private chat or a group, or None: edits, forwards and other updates
    are not read. In a group the flag says so, and whether the bot was named."""
    message = update.get("message")
    if not isinstance(message, dict) or any(key in message for key in FORWARDED):
        return None
    chat = message.get("chat")
    sender = message.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return None
    kind = chat.get("type")
    if kind not in ("private",) + GROUP_TYPES:
        return None
    try:
        update_id, chat_id, user_id = (
            int(update["update_id"]),
            int(chat["id"]),
            int(sender["id"]),
        )
    except (KeyError, TypeError, ValueError):
        return None
    if kind == "private" and chat_id != user_id:
        return None
    text = message.get("text")
    if not isinstance(text, str):
        text = message.get("caption") if isinstance(message.get("caption"), str) else ""
    name = clean(sender.get("first_name") or sender.get("username"), 40)
    group = kind in GROUP_TYPES
    return Incoming(
        update_id,
        chat_id,
        user_id,
        text,
        name,
        group=group,
        mention=group and _mentions(message, bot_name),
        attachments=_attachments(message),
    )


def _attachments(message: Dict[str, Any]) -> Tuple[Any, ...]:
    """The file a message carries, as a chat attachment: its id and size; the bytes come later."""
    from anka.cli.chat_team import Attachment

    found: List[Any] = []
    document = message.get("document")
    if isinstance(document, dict) and isinstance(document.get("file_id"), str):
        name = clean(document.get("file_name"), 120) or "file"
        size = int(document.get("file_size") or 0)
        kind = clean(document.get("mime_type"), 60)
        found.append(Attachment(name, f"telegram:{document['file_id']}", size, kind))
    pictures = message.get("photo")
    if isinstance(pictures, list) and pictures and isinstance(pictures[-1], dict):
        picture = pictures[-1]  # The largest size Telegram gives.
        if isinstance(picture.get("file_id"), str):
            size = int(picture.get("file_size") or 0)
            found.append(
                Attachment("photo.jpg", f"telegram:{picture['file_id']}", size, "image/jpeg")
            )
    return tuple(found)


def _answers_a_question(text: str) -> bool:
    """An approval of a held proposal, or a yes-code for a waiting task: the shared rules answer them."""
    from anka.cli.chat_approvals import spoken_of
    from anka.cli.chat_rules import approval_of

    return approval_of(text) is not None or spoken_of(text) is not None


def _owner_reply(bot: "Bot", workspace: Path, state: "State", incoming: Incoming, desk: Any) -> str:
    """The owner's private words that approve, answer or bring files: the shared chat rules decide,
    the same as in Slack and Discord; the files are fetched from Telegram now."""
    from anka.cli import chat_approvals, chat_team
    from anka.cli.chat_rules import PRIVATE, Held, held_path

    team = chat_team.load_state("telegram")
    fetch = _fetcher(bot)
    bridge = chat_team.Bridge(
        "telegram",
        workspace,
        str(state.user_id),
        team["members"],
        Held(held_path()),
        desk,
        approvals=chat_approvals.enabled(team),
        fetch=fetch,
    )
    msg = chat_team.Message(
        "telegram",
        PRIVATE,
        str(incoming.chat_id),
        str(incoming.user_id),
        incoming.name,
        incoming.text,
        attachments=incoming.attachments,
    )
    return bridge.handle(msg) or ""


STOP_HERE = re.compile(r"\s*(stop here|burada dur)\s*", re.I)


def end_carried(keep_account: Optional[int] = None) -> None:
    """A conversation carried on in Telegram ends when the pairing changes or goes (not for the same owner)."""
    from anka.conversation import handover
    from anka.conversation.session import SessionManager

    record = handover.current(SessionManager(), "telegram")
    if record is not None and record.get("chat_id") != keep_account:
        handover.end(SessionManager(), "telegram")


def _carried_reply(text: str) -> Optional[str]:
    """The owner's words for the conversation carried on here (anka/conversation/handover.py).

    The bot's own words (status, stop, help) are not carried: they go to the desk. None when no
    conversation is carried on, or the words are the desk's."""
    from anka.conversation import handover
    from anka.conversation.session import SessionManager

    manager = SessionManager()
    if STOP_HERE.fullmatch(text or ""):
        if handover.end(manager, "telegram"):
            return t("Stopped here. The conversation is no longer carried on in Telegram.")
        return None
    if handover.current(manager, "telegram") is None or command_of(text):
        return None
    if (text or "").startswith(
        ("/", "!")
    ):  # A command is never carried into the console from a chat.
        return t("Commands are not carried on in a chat. Say them at the computer.")
    try:
        handover.chat_in(manager, "telegram", text)
    except handover.HandoverError as exc:
        return str(exc)
    return t("Sent to the conversation. Its answer comes here when it is done.")


def _group_reply(
    bot: "Bot", workspace: Path, owner_id: int, incoming: Incoming, desk: Any
) -> Optional[str]:
    """A group message through the shared chat rules: a named member only, read words answered,
    other sentences held for the owner, with their files fetched on the owner's yes. None when
    nothing is said."""
    from anka.cli import chat_team
    from anka.cli.chat_rules import GROUP, Held, held_path

    team = chat_team.load_state("telegram")
    bridge = chat_team.Bridge(
        "telegram",
        workspace,
        str(owner_id),
        team["members"],
        Held(held_path()),
        desk,
        fetch=_fetcher(bot),
    )
    msg = chat_team.Message(
        "telegram",
        GROUP,
        str(incoming.chat_id),
        str(incoming.user_id),
        incoming.name,
        incoming.text,
        mention=incoming.mention,
        attachments=incoming.attachments,
    )
    return bridge.handle(msg)


def _fetcher(bot: "Bot") -> Callable[[Any], bytes]:
    """The download of one Telegram file for the rules of chat_team: size checked before any call."""
    from anka.cli import chat_team

    def fetch(item: Any) -> bytes:
        if int(item.size or 0) > MAX_FILE_BYTES:  # Refused before any download.
            raise chat_team.ChatError(t("The file is bigger than 20 MB."))
        try:
            return bot.fetch_file(item.url.split(":", 1)[1], item.size)
        except TelegramError as exc:
            raise chat_team.ChatError(str(exc)) from None

    return fetch


# State ------------------------------------------------------------------------


@dataclass
class State:
    user_id: int = 0
    last_update: int = 0
    steps: bool = False  # Off by default: each step is told only after the owner says yes.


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
        data.get("steps") is True,
    )


def save_state(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    body = {"user_id": state.user_id, "last_update": state.last_update, "steps": state.steps}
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


def _active(workspace: Path) -> List[Any]:
    return active_tasks(workspace)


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
        steps: Callable[[], bool] = lambda: False,
        set_steps: Callable[[bool], None] = lambda on: None,
        app: str = "Telegram",
    ) -> None:
        self.workspace = workspace
        self._clock = clock
        self._announce = announce
        self._steps, self._set_steps = steps, set_steps
        self._app = app  # The name the terminal shows: Telegram, Slack or Discord.
        self._confirm_until = 0.0
        self._steps_until = 0.0

    def answer(self, text: str) -> str:
        command = command_of(text)
        if command != "yes":
            # Only a yes right after a question says yes: to stopping, or to telling each step.
            self._confirm_until = 0.0
            self._steps_until = 0.0
        try:
            if command == "status":
                reply = status_text(self.workspace)
            elif command == "away":
                reply = away_text(self.workspace)
            elif command == "stop":
                reply = self._ask_stop()
            elif command == "steps":
                reply = self._ask_steps()
            elif command == "steps_off":
                self._set_steps(False)
                reply = t("Anka no longer tells you each step.")
            elif command == "yes" and self._steps_until and self._clock() <= self._steps_until:
                self._steps_until = 0.0
                self._set_steps(True)
                reply = t("Yes. Anka tells you each step when it starts and when it is done.")
            elif command == "yes":
                reply = self._stop_now()
            else:
                reply = help_text()
        except Exception:  # Nothing of the data is shown when it breaks; the terminal is told.
            self._announce(t("{app}: a question could not be answered", app=self._app))
            return t("Anka could not read its data just now.")
        if command:
            when = time.strftime("%H:%M:%S")
            self._announce(
                t("{time} {app}: {word} answered", time=when, app=self._app, word=command)
            )
        return reply

    def _store(self) -> Optional[TaskStore]:
        path = _tasks_path()
        return TaskStore(path) if path.is_file() else None

    def _ask_steps(self) -> str:
        if self._steps():
            return t("Anka already tells you each step.")
        self._steps_until = self._clock() + CONFIRM_SECONDS
        return t(
            "Tell you each step when it starts and when it is done? Send yes within a minute. "
            "Anything else keeps it off."
        )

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
        self._announce(t("{app} stopped {count} task(s)", app=self._app, count=len(stopped)))
        return t("Stopped {count} task(s).", count=len(stopped))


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
    echo(t("Connected to the bot @{name}.", name=clean(me.get("username"), 60)))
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
            if state.user_id != incoming.user_id:
                end_carried()  # Another account: nothing is carried on for it.
            state.user_id = incoming.user_id
            save_state(path, state)
            from anka.cli import chat_team

            # The owner and the private chat are kept for the shared chat rules, groups included.
            chat_team.save_state(
                "telegram",
                dict(
                    chat_team.load_state("telegram"),
                    owner=str(incoming.user_id),
                    dm=str(incoming.chat_id),
                ),
            )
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
            name=clean(me.get("username"), 60),
        )
    )
    desk = Desk(
        workspace,
        clock,
        echo,
        steps=lambda: state.steps,
        set_steps=lambda on: _set_steps(path, state, on),
    )
    news = News(workspace, clock, steps=lambda: state.steps)
    quiet_now = quiet_check(workspace)  # News waits in the outbox; in quiet hours only replies go.
    from anka.cli.chat_team import make_outbox

    outbox = make_outbox()
    outbox.recover("telegram")
    end_carried(keep_account=state.user_id)  # Carried on for an account no longer paired: ended.
    news.tick()
    bot_name = clean(me.get("username"), 60)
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
            incoming = read_incoming(update, bot_name)
            if incoming is None:
                continue
            if incoming.group:
                reply = _group_reply(bot, workspace, state.user_id, incoming, desk)
                if reply:
                    _send(outbox, bot, incoming.chat_id, reply, echo, sleep)
                continue
            if incoming.user_id != state.user_id:
                continue
            if incoming.attachments or _answers_a_question(incoming.text):
                reply = _owner_reply(bot, workspace, state, incoming, desk)
            else:
                reply = _carried_reply(incoming.text) or desk.answer(incoming.text)
            _send(outbox, bot, incoming.chat_id, reply, echo, sleep)
        due = news.tick()
        if due is not None:
            outbox.keep(
                "telegram", str(state.user_id), due, kind="news"
            )  # Sent below, or again later.
        outbox.flush("telegram", _sender(bot, sleep), echo, hold_news=quiet_now())
    return 0


def _set_steps(path: Path, state: State, on: bool) -> None:
    state.steps = on
    save_state(path, state)


def _sender(bot: Bot, sleep: Callable[[float], None]) -> Callable[[str, str, str], None]:
    """The send of one outbox message; a refusal by Telegram waits as Telegram asks, then is kept."""

    def send(conversation: str, text: str, thread: str) -> None:
        try:
            bot.send(int(conversation), text)
        except Refused as exc:
            sleep(exc.retry_after)
            raise

    return send


def _send(
    outbox: Outbox,
    bot: Bot,
    chat_id: int,
    text: str,
    echo: Callable[[str], None],
    sleep: Callable[[float], None],
) -> None:
    """Kept in the outbox, then sent; a message that does not go is sent again in order."""
    if not outbox.deliver("telegram", _sender(bot, sleep), str(chat_id), text, echo=echo):
        echo(t("Telegram did not take an answer; the next message is answered."))


def turn_off(echo: Callable[[str], None]) -> int:
    CredentialManager().delete_key(SERVICE)
    state_path().unlink(missing_ok=True)
    end_carried()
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
