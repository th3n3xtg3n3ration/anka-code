# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about helpers, in English and Turkish, that need no model to be understood.

A sentence that matches one of these patterns is a console action at once; any other request goes
to the model as before. Only the helper names that exist count, so near misses stay normal turns.
"""

import re
from typing import Collection, Optional, Tuple

END = r"[\s?.!]*"

STATUS = re.compile(
    r"what are the helpers doing|what are my helpers doing|what are the helpers working on"
    r"|yardımcılar ne yapıyor|yardımcılarım ne yapıyor|yardımcılar ne yapıyor mu",
    re.IGNORECASE,
)
STOP_ONE = re.compile(
    r"(?:stop|end) helper #?(\d+)|#?(\d+)\.? yardımcıyı durdur|(\d+) numaralı yardımcıyı durdur",
    re.IGNORECASE,
)
STOP_ALL = re.compile(
    r"(?:stop|end) (?:all |the )?helpers|(?:bütün |tüm )?yardımcıları durdur", re.IGNORECASE
)
NOTES_EN = re.compile(r"what does (\S+) know(?: about (.+?))?", re.IGNORECASE)
NOTES_TR = re.compile(r"(\S+) yardımcı\S* (?:(.+?) hakkında )?ne biliyor", re.IGNORECASE)
TAKE = re.compile(r"take (?:this |the )?helper with me|bu yardımcıyı (?:yanıma|benimle) al", re.I)
IMPORT = re.compile(
    r"import (?:this |the )?helper(?: file)?|bu yardımcı dosyasını (?:içe )?aktar", re.I
)
ASK_ALL = re.compile(
    r"(?:ask all helpers|ask the helpers|bütün yardımcılara sor|tüm yardımcılara sor)\s*:\s*(.+)",
    re.IGNORECASE | re.DOTALL,
)
# A crew: "work on this as a crew: AIM" (or as a team), "bunu ekip olarak yapın: AIM", or "crew kur: AIM".
# The aim is the text after the colon.
TEAM = re.compile(
    r"(?:work on (?:this|it|that) as a (?:crew|team)|do (?:this|it|that) as a (?:crew|team)|crew kur)\s*:\s*(.+)"
    r"|bunu ekip olarak (?:yap|çalış|hallet)\S*\s*:\s*(.+)",
    re.IGNORECASE | re.DOTALL,
)
MAY = re.compile(
    r"helper|yardımcı|take |import|stop|durdur|know|biliyor|ask all|bütün|tüm|aktar|yanıma"
    r"|team|ekip|crew",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    return " ".join(text.split()).rstrip("?.! ")


def _named(words: str, names: Collection[str]) -> str:
    """The one helper name the words say, as whole words; another or none gives nothing."""
    said = [name for name in names if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", words, re.I)]
    return said[0] if len(said) == 1 else ""


def beside(text: str) -> bool:
    """Whether a plain sentence is about the sub-agents and helpers that run now, so that it is
    carried out while the agent works, as /agents is; it does not wait as a message would."""
    picked = pick(text, ())
    return picked is not None and picked[0] == "agents"


def pick(text: str, names: Collection[str] = ()) -> Optional[Tuple[str, str]]:
    """The console action and its argument for a plain sentence about helpers, or None."""
    if not MAY.search(text):
        return None
    asked = ASK_ALL.fullmatch(text.strip())
    if asked:  # The question is kept as it was typed.
        return "helper_all", asked.group(1).strip()
    team = TEAM.fullmatch(text.strip())
    if team:  # Asks for one yes, with the money shown, in the crew command.
        return "crew", (team.group(1) or team.group(2)).strip()
    line = _clean(text)
    if STATUS.fullmatch(line):
        return "agents", ""
    stop = STOP_ONE.fullmatch(line)
    if stop:
        return "agents", f"stop {next(group for group in stop.groups() if group)}"
    if STOP_ALL.fullmatch(line):
        return "agents", "stop"
    if TAKE.fullmatch(line):
        name = _named(line, names) or (next(iter(names)) if len(names) == 1 else "")
        if not name:  # Which one is not said and there are several: the console says so.
            return ("helper", "export") if names else None
        return "helper", f"{name} export {name}.anka-helper.json"
    if IMPORT.match(line):
        rest = IMPORT.sub("", line, count=1).strip()
        path = rest.split()[-1] if rest and "." in rest.split()[-1] else ""
        return ("helper", f"import {path}") if path else ("helper", "import")
    for pattern in (NOTES_EN, NOTES_TR):
        found = pattern.fullmatch(line)
        if found and found.group(1).lower() in {name.lower() for name in names}:
            name = found.group(1).lower()
            subject = (found.group(2) or "").strip()
            real = next(item for item in names if item.lower() == name)
            return ("helper", f"{real} find {subject}") if subject else ("helper", f"{real} page")
    return None
