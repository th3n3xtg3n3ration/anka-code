# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signing in to other sites: "sign in to X", "I am signed in to X", "sign me out of X".

The user signs in himself in a window of Anka's browser; Anka keeps only that site's cookies, and
only when the user says he is done. Forgetting a site deletes what was kept for it, after a yes.
"""

from __future__ import annotations

import asyncio
from typing import Any

from anka.agent import browse, sign_in
from anka.cli import plain_words
from anka.cli.language import t

SIGN_IN = plain_words.SIGN_IN
SIGN_DONE = plain_words.SIGN_DONE
SIGN_FORGET = plain_words.SIGN_FORGET
SIGN_LIST = plain_words.SIGN_LIST
SIGN_USE = plain_words.SIGN_USE


def _site(found: Any) -> str:
    """The site the sentence names, whichever of its two forms (English or Turkish) matched."""
    return found.group("url") or found.group("tr") or ""


def _host(raw: str) -> str:
    """The host the user named: an https address, or a bare name that becomes one."""
    text = raw.strip().rstrip(".!?")
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    return sign_in.host_of(text)


async def command(shell: Any, argument: str) -> None:
    """One /signin line from the chat: sign in, finish a sign-in, forget a site, or list them."""
    text = " ".join(argument.split()).rstrip("?.! ")
    if SIGN_LIST.fullmatch(text):
        names = sign_in.names()
        shell.console.print(
            t("Signed in to: {names}", names=", ".join(names))
            if names
            else t("You are not signed in to any site that Anka keeps.")
        )
        return
    found = SIGN_IN.fullmatch(text)
    if found:
        await _begin(shell, _site(found))
        return
    found = SIGN_DONE.fullmatch(text)
    if found:
        await _finish(shell, _site(found))
        return
    found = SIGN_USE.fullmatch(text)
    if found:
        await _use_here(shell, _site(found))
        return
    found = SIGN_FORGET.fullmatch(text)
    if found:
        await _forget(shell, _site(found))
        return
    raise RuntimeError(
        t(
            "Say it as: sign in to example.com; I am signed in to example.com; sign me out of example.com."
        )
    )


def _browser(shell: Any) -> str:
    toolbox = shell.agent.toolbox
    if not toolbox.browser:
        raise RuntimeError(t("No browser is installed to browse with."))
    return toolbox.browser


async def _begin(shell: Any, raw: str) -> None:
    host = _host(raw)
    if not host:
        raise RuntimeError(t("Name a site with its secure address, such as example.com."))
    browser = _browser(shell)
    if not sign_in.sealed():
        if not await shell._yes(
            t(
                "Your sign-in is kept as plain text, readable only by you: the encryption needs the cryptography package. Sign in anyway?"
            )
        ):
            shell.console.print(t("Nothing was changed."))
            return
    url = "https://" + host + "/"
    await asyncio.to_thread(sign_in.begin, browser, url)
    shell.console.print(
        t(
            "A window of Anka's browser is open at {host}. Sign in there yourself, then say: I am signed in to {host}.",
            host=host,
        )
    )


async def _finish(shell: Any, raw: str) -> None:
    host = _host(raw)
    if not host:
        raise RuntimeError(t("Name a site with its secure address, such as example.com."))
    count = await asyncio.to_thread(sign_in.finish, host)
    shell.console.print(
        t(
            "Kept the sign-in of {host} ({count} cookies). Anka uses it only for that site.",
            host=host,
            count=count,
        )
    )


async def _forget(shell: Any, raw: str) -> None:
    host = _host(raw)
    if not host:
        raise RuntimeError(t("Name a site with its secure address, such as example.com."))
    gone = await asyncio.to_thread(sign_in.forget, host)
    shell.console.print(
        t("Forgot the sign-in of {host}.", host=host)
        if gone
        else t("There was no sign-in kept for {host}.", host=host)
    )


async def _use_here(shell: Any, raw: str) -> None:
    """The one yes that lets this conversation use the kept sign-in of a site; it names the site."""
    host = _host(raw)
    if not host or not sign_in.load(host):
        raise RuntimeError(t("No sign-in is kept for that site. Sign in first."))
    question = t("Use your sign-in at {host} in this conversation?", host=host)
    if not await shell._yes(question):
        shell.console.print(t("Nothing was changed."))
        return
    toolbox = shell.agent.toolbox
    if toolbox._browsing is None:
        toolbox._browsing = browse.Browsing(toolbox.browser, toolbox.inside_project)
    toolbox._browsing.approved_hosts.add(host)
    shell.console.print(t("This conversation may use your sign-in at {host}.", host=host))
