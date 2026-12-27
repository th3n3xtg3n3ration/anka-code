# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The terminal side of `anka chat`: set up Slack or Discord, run them, name group members, and
approve or refuse the work that group members ask for. Every action here is the owner's own."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

from anka.cli import chat_discord, chat_files, chat_slack, chat_team, chat_teams
from anka.cli.chat_rules import Held, held_path
from anka.cli.chat_team import (
    APPS,
    ChatError,
    Link,
    decide,
    list_held,
    load_state,
    run_app,
    save_state,
    setup_app,
    state_path,
)
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.execution.filelock import exclusive

USAGE = "anka chat setup|run|off|pending|approve N|refuse N|send APP ID FILE|members APP add|remove|list [ID]|news APP me|channel ID"


def _link(app: str, base: Optional[str] = None) -> Optional[Link]:
    """The live link of one app, with its tokens from CredentialManager; None when not set up."""
    keys = CredentialManager()
    if app == "slack":
        app_token, bot_token = (
            keys.get_key(chat_slack.APP_SERVICE),
            keys.get_key(chat_slack.BOT_SERVICE),
        )
        return chat_slack.SlackLink(app_token, bot_token) if app_token and bot_token else None
    if app == "discord":
        token = keys.get_key(chat_discord.SERVICE)
        return chat_discord.DiscordLink(token) if token else None
    return None


def _asked(app: str, secret: Callable[[str], str]) -> Optional[Dict[str, str]]:
    """The tokens of one app as typed; None when one is not of its shape (nothing is kept then)."""
    if app == "slack":
        app_token = secret(t("App token (xapp-)"))
        bot_token = secret(t("Bot token (xoxb-)"))
        if not chat_slack.valid_tokens(app_token, bot_token):
            return None
        return {chat_slack.APP_SERVICE: app_token, chat_slack.BOT_SERVICE: bot_token}
    token = secret(t("Bot token"))
    return {chat_discord.SERVICE: token} if chat_discord.valid_token(token) else None


def _link_of(app: str, tokens: Dict[str, str]) -> Link:
    if app == "slack":
        return chat_slack.SlackLink(tokens[chat_slack.APP_SERVICE], tokens[chat_slack.BOT_SERVICE])
    return chat_discord.DiscordLink(tokens[chat_discord.SERVICE])


def setup(app: str, echo, secret, confirm, should_stop=lambda: False, ask=None) -> int:
    if (
        app == "telegram"
    ):  # Its own pairing and token, the same as anka telegram setup (no run here).
        from anka.cli import telegram

        code = telegram.run_setup(
            echo,
            lambda: secret(t("Telegram bot token")),
            confirm,
            telegram.default_bot,
            should_stop=should_stop,
        )
        return code
    if app == "teams":  # No bot to pair: a workflow link, the owner's id and a token, all typed.
        return chat_teams.setup_teams(echo, secret, ask or (lambda question: ""), Path.cwd())
    if app not in APPS:
        echo(t("Use: anka chat setup slack or discord"))
        return 1
    tokens = _asked(app, secret)
    if tokens is None:
        echo(t("These are not the tokens of {app}. Nothing was saved.", app=app))
        return 1
    try:
        code = setup_app(app, _link_of(app, tokens), echo, confirm, should_stop)
    except ChatError as exc:
        echo(str(exc))
        return 1
    if code == 0:  # Saved only once the owner is paired, so a half setup keeps no token.
        keys = CredentialManager()
        for service, token in tokens.items():
            keys.set_key(service, token)
    return code


def run(workspace: Path, echo, should_stop=lambda: False) -> int:
    """Every configured app runs in its own thread until Ctrl+C."""
    threads: List[threading.Thread] = []
    stop = threading.Event()

    def stopped() -> bool:
        return stop.is_set() or should_stop()

    if chat_teams.workflow_link():  # Teams' news only: its work comes through `anka webcall serve`.
        thread = threading.Thread(
            target=chat_teams.run_news,
            args=(workspace, stopped),
            name="anka-chat-teams",
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    for app in APPS:
        link = _link(app)
        if link is None or not load_state(app)["owner"]:
            continue
        thread = threading.Thread(
            target=run_app,
            args=(app, workspace, link, echo, stopped),
            name=f"anka-chat-{app}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    if not threads:
        echo(t("No chat app is set up. Run: anka chat setup slack"))
        return 1
    try:
        _wait(threads, stopped)
    except KeyboardInterrupt:
        # Ctrl+C ends it quietly: the listeners see the stop and close their connections.
        stop.set()
    return 0


def _wait(threads: List[threading.Thread], should_stop: Callable[[], bool]) -> None:
    """Returns when every app thread has ended or the run is stopped; Ctrl+C is raised here."""
    while any(thread.is_alive() for thread in threads) and not should_stop():
        for thread in threads:
            thread.join(0.5)


def off(app: str, echo) -> int:
    if app not in APPS:
        echo(t("Use: anka chat setup slack or discord"))
        return 1
    keys = CredentialManager()
    for service in (
        (chat_slack.APP_SERVICE, chat_slack.BOT_SERVICE)
        if app == "slack"
        else (chat_discord.SERVICE,)
    ):
        keys.delete_key(service)
    state_path(app).unlink(missing_ok=True)
    echo(t("{app} is off: the tokens and the pairing are deleted.", app=app))
    return 0


def members(app: str, action: str, who: str, echo) -> int:
    if app not in APPS + ("telegram",):
        echo(t("Use: anka chat setup slack or discord"))
        return 1
    with exclusive(
        state_path(app).with_suffix(".lock")
    ):  # Read again under the lock: two commands may run.
        return _members(app, action, who, echo)


def _members(app: str, action: str, who: str, echo) -> int:
    state = load_state(app)
    if action == "list":
        echo("\n".join(state["members"]) or t("No member is named."))
        return 0
    if not who:
        echo(t("Give the id of the member."))
        return 1
    if action == "add" and who not in state["members"]:
        state["members"].append(who)
    elif action == "remove":
        state["members"] = [m for m in state["members"] if m != who]
    elif action != "add":
        echo(t("Use: anka chat members {app} add|remove|list [ID]", app=app))
        return 1
    save_state(app, state)
    echo(t("Members of {app}: {count}.", app=app, count=len(state["members"])))
    return 0


def pending(echo) -> int:
    lines = list_held(Held(held_path()))
    echo("\n".join(lines) if lines else t("No proposal waits for you."))
    return 0


def answer(verb: str, number: int, echo) -> int:
    held = Held(held_path())
    item = held.find(number)
    app = str(item.get("app", "")) if item else ""
    fetch = None
    if app in APPS:
        link = _link(app)
        fetch = link.fetch if link is not None else None
    elif app == "telegram":  # Its files are fetched with the Telegram token, as in the chat.
        from anka.cli import telegram

        token = CredentialManager().get_key(telegram.SERVICE)
        if token:
            fetch = telegram._fetcher(telegram.default_bot(token))
    echo(decide(held, verb, number, fetch=fetch))
    return 0


def send(app: str, who: str, file: str, root: Path, echo, confirm) -> int:
    """One file of the project to one person, after the owner has seen both and said yes."""
    link = _link(app) if app in APPS else None
    if link is None:
        echo(t("{app} is not set up. Run: anka chat setup {app}", app=app or "slack"))
        return 1
    return chat_files.send_file(link, app, who, file, root, echo, confirm)


def news(app: str, where: str, echo, confirm) -> int:
    """Where the news of finished work goes: the owner's private chat ("me"), or one channel that
    the owner names and says yes to. Only that channel gets the news; nothing else is posted."""
    if app not in APPS:
        echo(t("Use: anka chat news slack|discord me|channel ID"))
        return 1
    state = load_state(app)
    if not state["owner"]:
        echo(t("{app} is not set up. Run: anka chat setup {app}", app=app))
        return 1
    if where == "me":
        state["news"] = ""
    elif re.fullmatch(r"[A-Za-z0-9]{3,40}", where):
        if not confirm(
            t(
                "Send the news of finished work to the channel {channel} in {app}?",
                channel=where,
                app=app,
            )
        ):
            echo(t("Nothing was changed."))
            return 1
        state["news"] = where
    else:
        echo(t("Use: anka chat news slack|discord me|channel ID"))
        return 1
    save_state(app, state)
    echo(
        t("News of {app} goes to: {where}.", app=app, where=state["news"] or t("your private chat"))
    )
    return 0


def approvals(app: str, switch: str, echo) -> int:
    """Lets the owner answer a waiting task from the private chat of this app, or not. Off by default."""
    if app not in APPS + ("telegram",) or switch not in ("on", "off"):
        echo(t("Use: anka chat approvals slack|discord on|off"))
        return 1
    state = load_state(app)
    if switch == "on" and not state["owner"]:
        echo(t("{app} is not set up. Run: anka chat setup {app}", app=app))
        return 1
    state["approvals"] = switch == "on"
    save_state(app, state)
    echo(
        t(
            "Answers to waiting tasks from the {app} chat: {state}.",
            app=app,
            state=t("on") if switch == "on" else t("off"),
        )
    )
    return 0


def main(
    args: List[str], workspace: Path, echo, secret, confirm, should_stop=lambda: False, ask=None
) -> int:
    action = args[0].lower() if args else ""
    rest = args[1:]
    if action == "setup":
        return setup(rest[0].lower() if rest else "", echo, secret, confirm, should_stop, ask)
    if action == "run":
        return run(workspace, echo, should_stop)
    if action == "off":
        return off(rest[0] if rest else "", echo)
    if action == "pending":
        return pending(echo)
    if action in ("approve", "refuse") and rest and rest[0].isdigit():
        return answer("approve" if action == "approve" else "refuse", int(rest[0]), echo)
    if action == "news" and len(rest) == 1 and rest[0].lower() == "me":  # Every connected app.
        apps = [app for app in CHAT_APPS + ("telegram",) if app != "teams" and connected(app)]
        codes = [news(app, "me", echo, confirm) for app in apps] or [1]
        return max(codes)
    if action == "news" and len(rest) == 2 and rest[1].lower() == "me":
        return news(rest[0].lower(), "me", echo, confirm)
    if action == "news" and len(rest) == 2 and rest[1].lower() != "channel":  # "news slack C123"
        return news(rest[0].lower(), rest[1], echo, confirm)
    if action == "news" and len(rest) == 3 and rest[1].lower() == "channel":
        return news(rest[0].lower(), rest[2], echo, confirm)
    if action == "approvals" and len(rest) == 2:
        return approvals(rest[0], rest[1], echo)
    if action == "send" and len(rest) == 2:  # "to me": the saved owner of this chat app.
        # Both orders are read: "send APP FILE" and "send FILE APP", as the plain sentence gives it.
        app, file = (
            (rest[0], rest[1]) if rest[0].lower() in APPS + ("telegram",) else (rest[1], rest[0])
        )
        app = app.lower()
        owner = chat_team.load_state(app)["owner"] if app in APPS + ("telegram",) else ""
        if not owner:
            echo(t("{app} is not set up. Run: anka chat setup {app}", app=app or "slack"))
            return 1
        return send(app, owner, file, workspace, echo, confirm)
    if action == "send" and len(rest) == 3:
        return send(rest[0], rest[1], rest[2], workspace, echo, confirm)
    if action == "members" and len(rest) >= 2:
        return members(rest[0], rest[1], rest[2] if len(rest) > 2 else "", echo)
    echo(t("Use: {usage}", usage=USAGE))
    return 1


# Console helpers: what is connected, what listens, where news goes, what waits. Nothing here
# keeps a token; the console asks for it and passes it on.

NAMES = {"slack": "Slack", "discord": "Discord", "teams": "Teams", "telegram": "Telegram"}
CHAT_APPS = ("slack", "discord", "teams")


def connected(app: str) -> bool:
    if app == "telegram":
        from anka.cli import telegram

        return bool(CredentialManager().get_key(telegram.SERVICE)) and bool(
            telegram.load_state(telegram.state_path()).user_id
        )
    if app == "teams":
        return bool(chat_teams.workflow_link())
    return bool(load_state(app)["owner"]) and _link(app) is not None


def connected_apps() -> List[str]:
    return [app for app in CHAT_APPS + ("telegram",) if connected(app)]


def listen_arguments() -> List[List[str]]:
    """The anka commands that listen: one for the chat apps, one for Telegram; none when unset."""
    found = []
    if any(connected(app) for app in CHAT_APPS):
        found.append(["chat", "run"])
    if connected("telegram"):
        found.append(["telegram"])
    return found


def quiet_span(start: int, end: int) -> str:
    """Quiet hours as the settings write them: 23 and 7 mean 23:00-07:00."""
    if not (0 <= start <= 23 and 0 <= end <= 23) or start == end:
        raise ValueError(t("Quiet hours look like 23 and 7, between 0 and 23."))
    return f"{start:02d}:00-{end:02d}:00"


def status_lines(workspace: Path, listening: set, quiet: str) -> List[str]:
    """The calm screen of /chat: at most eight lines."""
    from anka.cli.chat_outbox import waiting

    lines = []
    news_parts = []
    for app in CHAT_APPS + ("telegram",):
        if not connected(app):
            lines.append(t("{app}: not connected", app=NAMES[app]))
            continue
        lines.append(
            t("{app}: connected, listening", app=NAMES[app])
            if app in listening
            else t("{app}: connected, not listening", app=NAMES[app])
        )
        if app == "teams":
            news_parts.append(f"{NAMES[app]} {t('workflow')}")
        elif app in CHAT_APPS:
            place = load_state(app)["news"]
            news_parts.append(f"{NAMES[app]} {place}" if place else f"{NAMES[app]} {t('you')}")
        else:
            news_parts.append(f"{NAMES[app]} {t('you')}")
    lines.append(t("News goes to: {where}", where=", ".join(news_parts) or t("nobody")))
    lines.append(t("Quiet hours: {hours}", hours=quiet or t("off")))
    lines.append(t("Waiting to be sent: {count}", count=len(waiting())))
    return lines[:8]


def drop_waiting(echo, app: Optional[str] = None) -> int:
    from anka.cli.chat_outbox import clear

    count = clear(app)
    echo(t("Thrown away: {count} waiting message(s).", count=count))
    return 0
