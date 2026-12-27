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
    r"bütün|tüm|search|ara",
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
    return None
