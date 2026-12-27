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
    {
        "delete_file",
        "rename_symbol",
        "fetch_url",
        "browse",
        "ask_user",
        "note_choice",
        "anka_help",
        "edit_files",
        "rewrite_code",
        "read_batch",
    }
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
    # Several reads at once, in one step.
    "read_batch": re.compile(
        r"\b(?:several|multiple|many|at once|together|all of|each of)\b[^.?!]{0,40}"
        r"\b(?:files|reads?|functions|modules)\b|birkaç|bir seferde|hepsini oku\w*",
        re.IGNORECASE,
    ),
    # Code of one shape, found and rewritten by its structure.
    "rewrite_code": re.compile(
        r"\b(?:rewrite\w*|refactor\w*|pattern\w*|shape|every (?:call|use|usage|occurrence)s?"
        r"|all (?:the )?(?:calls|uses|usages)|yeniden yaz\w*|kalıp\w*|desen\w*)\b",
        re.IGNORECASE,
    ),
    # Several files at once: a plural, or a count of files.
    "edit_files": re.compile(
        r"\b(?:several files|all (?:the )?files|many files|each file|every file"
        r"|dosyalar\w*|birkaç dosya\w*|tüm dosya\w*|hepsini|her dosya\w*)\b",
        re.IGNORECASE,
    ),
}


def wanted_tools(request: str, mode: str) -> Set[str]:
    """Return the optional tools that this request, in this mode, calls for."""
    found = {name for name, pattern in ASKS.items() if pattern.search(request)}
    if mode == "plan":  # Plan mode ends by asking the user whether to carry the plan out.
        found.add("ask_user")
    return found
