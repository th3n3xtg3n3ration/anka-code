# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about sources, memory, rules, skills, the overview and guidance.

In English and Turkish, and understood without a model. A sentence that matches one of these
patterns runs its console command at once (the commands that change something ask first); any
other request goes on as before. A path or an address must really look like one, and a rule
name must be one word, so near misses such as "add a folder for tests" stay normal requests.
"""

import re
from typing import Optional, Tuple

END = r"[\s?.!]*"
COLON = r":?\s*"
PATH_LIKE = re.compile(r"^(?:/|~|\.{1,2}/|[A-Za-z]:[\\/]|\\\\)\S")
ADDRESS = r"(https?://\S+)"
MAY = re.compile(
    r"folder|klas[öo]r|page|sayf|source|kaynak|remember|hatırla|know|biliyor|hakk[ıi]m|forget"
    r"|unut|rule|kural|skill|beceri|overview|genel bak|guidance|yönerge|projects|projelerim|"
    r"bütün|tüm|search|ara|\bbug\b|hata|chang|new|değişti|yeni|setting|ayar|model|kiro|feedback"
    r"|geri bildirim|\blog\b|günlü[kğ]",
    re.IGNORECASE,
)

SOURCE_ADD = re.compile(
    r"(?:add|include) (?:this |the )?(?:folder|(?:web )?page)(?: as a source)?"
    rf"{COLON}(\S.*)|(?:bu )?klas[öo]r[üu](?: kaynak olarak)? ekle{COLON}(\S.*)"
    rf"|(?:bu )?(?:sayfayı|sayfayi|sayfa)(?: kaynak olarak)? ekle{COLON}(\S.*)",
    re.IGNORECASE,
)
SOURCE_FIND = re.compile(
    rf"search (?:my|the) sources(?: for| about)?{COLON}(.*)|"
    rf"(?:kaynaklarımda|kaynaklarda) (?:ara|arat)\w*{COLON}(.*)",
    re.IGNORECASE,
)
ABOUT_ME = re.compile(
    r"what do you (?:remember|know) about me|(?:benim )?hakk[ıi]mda ne (?:hatırlıyor|biliyor)sun"
    r"|beni(?: hakkında)? ne (?:hatırlıyor|biliyor)sun",
    re.IGNORECASE,
)
FORGET = re.compile(rf"forget (?:that|it|this){COLON}(.*)|(?:bunu|şunu|onu) unut{COLON}(.*)", re.I)
REMEMBER_ALL = re.compile(
    rf"remember this for all my projects{COLON}(\S.*)|"
    rf"bunu (?:tüm|bütün) projelerim(?:de|için) hatırla{COLON}(\S.*)",
    re.IGNORECASE,
)
RULE = re.compile(r"load the rule ([\w.-]+)|([\w.-]+) kuralını yükle", re.IGNORECASE)
SKILL = re.compile(rf"add this skill{COLON}(\S.*)|bu beceriyi ekle{COLON}(\S.*)", re.IGNORECASE)
OVERVIEW = re.compile(r"write (?:a |the )?project overview|proje genel bak\w+ yaz", re.IGNORECASE)
GUIDANCE = re.compile(
    rf"use the guidance at {ADDRESS}|(?:şu )?{ADDRESS} (?:adresindeki|adresteki) yönergeyi kullan"
    rf"|şu adresteki yönergeyi kullan{COLON}{ADDRESS}",
    re.IGNORECASE,
)

VERSION = r"v?(\d+\.\d+(?:\.\d+)?)"
# Anka's own setup. Each names a thing of Anka, so that a request about the project's code
# ("report the bug in cart.py", "which model is best for Python") stays a request.
SETUP = [
    (
        r"(?:write|make|prepare|create) (?:a |the )?bug report(?: for (?:this|anka))?"
        r"|prepare a report to attach to my bug|hata (?:raporu|bildirimi)(?: için rapor)? hazırla",
        "bug_report",
        "",
    ),
    (
        rf"(?:what changed|what is new|what's new) in (?:anka |version |release )*{VERSION}"
        rf"|{VERSION} sürümünde (?:neler|ne) (?:değişti|var|yeni)",
        "changes",
        None,
    ),
    (
        r"(?:what changed|what is new|what's new) in (?:the (?:last|latest|new) release|anka)"
        r"|(?:son|yeni) sürümde (?:neler|ne) (?:değişti|var|yeni)|anka'?da yeni ne var",
        "changes",
        "",
    ),
    (
        r"which of my (?:saved )?settings (?:have an old default|are (?:old|outdated))"
        r"|are any of my settings outdated|ayarlarımdan eski varsayılan kalan var mı"
        r"|hangi ayarlarım eski(?:miş)?",
        "outdated",
        "",
    ),
    (
        r"(?:which|what) models can i (?:choose|use|pick)(?: from)?"
        r"|(?:list|show)(?: me)? the models(?: i can (?:choose|use))?"
        r"|hangi modelleri (?:seçebilirim|kullanabilirim)|modelleri (?:listele|göster)",
        "models",
        "",
    ),
    (
        r"(?:take over|import|bring(?: over)?) my kiro (?:settings|agents|servers)"
        r"(?: and (?:settings|agents|servers))?(?: over)?|kiro ayarlarımı (?:al|aktar|taşı)",
        "kiro_import",
        "",
    ),
    (
        r"(?:send )?feedback(?: to the makers)?: *(\S.*)|tell the makers(?: that)?:? (\S.*)"
        r"|(?:yapımcılara )?geri bildirim(?: gönder)?: *(\S.*)",
        "feedback",
        None,
    ),
    (r"write more to the log|günlüğe daha (?:fazla|çok) yaz", "setting", "log_detail info"),
    (
        r"(?:log less|write less to the log)(?:, only the errors)?|günlüğe daha az yaz"
        r"|günlüğe (?:sadece|yalnızca) hataları yaz",
        "setting",
        "log_detail errors",
    ),
]
SETUP_RULES = [(re.compile(pattern, re.I), name, value) for pattern, name, value in SETUP]


def _clean(text: str) -> str:
    return " ".join(text.split()).rstrip("?.! ")


def _first(match: "re.Match[str]") -> str:
    """The text of the one alternative that matched, or "" when it had none."""
    return next((group.strip() for group in match.groups() if group), "")


def pick(text: str) -> Optional[Tuple[str, str]]:
    """The console action and its argument for a plain sentence, or None for a normal request."""
    if not MAY.search(text):
        return None
    line = _clean(text)
    found = SOURCE_ADD.fullmatch(line)
    if found:
        value = _first(found)
        if PATH_LIKE.match(value) or re.match(r"https?://\S+$", value, re.I):
            return "sources_add", value
        return None
    found = SOURCE_FIND.fullmatch(line)
    if found:
        words = _first(found)
        return ("sources_find", words) if words else ("sources_list", "")
    if ABOUT_ME.fullmatch(line):
        return "memory_about", ""
    found = FORGET.fullmatch(line)
    if found:
        return "memory_forget", _first(found)
    found = REMEMBER_ALL.fullmatch(line)
    if found:
        return "remember_all", _first(found)
    found = RULE.fullmatch(line)
    if found:
        return "rule", _first(found)
    found = SKILL.fullmatch(line)
    if found:
        value = _first(found)
        return ("skill_add", value) if PATH_LIKE.match(value) else None
    if OVERVIEW.fullmatch(line):
        return "overview", ""
    found = GUIDANCE.fullmatch(line)
    if found:
        return "guidance_add", _first(found)
    for pattern, name, value in SETUP_RULES:
        found = pattern.fullmatch(line)
        if found:
            return name, _first(found) if value is None else value
    return None
