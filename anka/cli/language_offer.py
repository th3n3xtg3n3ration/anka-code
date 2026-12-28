# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Offers once to switch the console to the language of the first sentence typed in another one.

A language the person chose (saved with /language) is never changed, and the offer is not asked
again whatever the answer. The sentence itself is not changed or lost.
"""

from __future__ import annotations

from typing import Any

from anka.cli import language
from anka.cli.ui.select import Option


async def offer(shell: Any, text: str) -> None:
    if language.saved_choice() or language.offer_asked():
        return
    code = language.guess(text)
    if not code or code == language.current():
        return
    question, yes, no = language.SWITCH_OFFER[code]
    language.mark_offer_asked()
    choice = await shell.screen.choose_async(
        question, [Option("yes", yes, key="y"), Option("", no, key="n")], "yes"
    )
    if choice == "yes":
        language.use(code)
        language.save(code)
