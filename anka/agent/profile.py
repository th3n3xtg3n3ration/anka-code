# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The built-in tools a small local model is shown. Every other tool stays callable by name."""

from __future__ import annotations

import re
from typing import Set

# A local model whose window is this many tokens or fewer is offered the short list.
SMALL_WINDOW = 40_000
# Offered with every request.
CORE = frozenset(
    {
        "list_files",
        "search",
        "read_file",
        "edit_file",
        "write_file",
        "run_command",
        "code_map",
        "update_plan",
    }
)
# No request calls for "note_choice": a small model has enough to do with the work itself.
OPTIONAL = frozenset(
    {"delete_file", "rename_symbol", "fetch_url", "browse", "ask_user", "note_choice", "anka_help"}
)
# What in the request, in English or Turkish, calls for an optional tool.
ASKS = {
    "delete_file": re.compile(
        r"\b(?:delet\w*|remov\w*|drop|erase|sil\w*|kaldır\w*|temizle\w*)\b", re.IGNORECASE
    ),
    "rename_symbol": re.compile(
        r"\b(?:renam\w*|adlandır\w*|adını|ismini|yeniden ad\w*)", re.IGNORECASE
    ),
    "fetch_url": re.compile(
        r"https?://|\b(?:fetch\w*|url|web\w*|internet|online|docs?|documentation|download\w*"
        r"|sayfa\w*|belge\w*|dokümantasyon\w*|site\w*)\b",
        re.IGNORECASE,
    ),
    # Using a site: opening, reading, clicking and typing, in English or Turkish.
    "browse": re.compile(
        r"\b(?:browse\w*|browser\w*|click\w*|log ?in|sign ?in|sign ?up|checkout|button|form"
        r"|tıkla\w*|tarayıcı\w*|giriş\w*|formu?|butona?|sipariş\w*|satın\w*)\b|https?://",
        re.IGNORECASE,
    ),
    # Anka itself: its name, or a slash command that stands alone; not a path such as /usr/lib.
    "anka_help": re.compile(
        r"\banka\b(?![/.\\])|(?:^|\s)/[a-z][a-z-]*(?=$|[\s.,;:!?)])", re.IGNORECASE
    ),
    "ask_user": re.compile(r"\?|\b(?:which|choose|ask|hangi\w*|sor\w*|seç\w*)\b", re.IGNORECASE),
}


def wanted_tools(request: str, mode: str) -> Set[str]:
    """Return the optional tools that this request, in this mode, calls for."""
    found = {name for name, pattern in ASKS.items() if pattern.search(request)}
    if mode == "plan":  # Plan mode ends by asking the user whether to carry the plan out.
        found.add("ask_user")
    return found
