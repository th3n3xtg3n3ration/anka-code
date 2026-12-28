# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about the lead of small models, in English and Turkish, that need no model.

"Split this up, give the parts to small models and check the results yourself: AIM" starts /parts
with AIM as the goal. "tell part 2: use a table" sends words to a part that runs now. A sentence
that only splits ("split this function") or only names small models is an ordinary request: it
needs both the split and the lead, and the goal after a colon. Anything unclear goes to the model.
"""

import re
from typing import Optional, Tuple

SPLIT = re.compile(
    r"parçalara (?:böl|ayır)|işi parçala|split (?:this|it|that|the work|the task)"
    r"(?: up)?(?: into parts)?(?=\s*(?:,|;|and\b|ve\b|$))"
    r"|divide (?:this|it|that)(?: up)?(?=\s*(?:,|;|and\b|$))",
    re.IGNORECASE,
)
LEAD = re.compile(
    r"küçük modellere|küçük modellerle|küçük modeller|sen kontrol|kontrol(?:ünü)? sen|sen denetle"
    r"|dağıt|smaller models|small models|cheaper models|yourself|you check|you lead|you manage"
    r"|delegate",
    re.IGNORECASE,
)
# A lead sentence that is clear without the split: "sen yönet" / "you lead".
LEAD_ONLY = re.compile(r"sen yönet|işi yönet|you lead|lead (?:this|it|them)\b", re.IGNORECASE)
COLON = re.compile(r"\s*[:：]\s*(.+)", re.DOTALL)
TELL_EN = re.compile(r"tell part (\d+)\s*[:,]\s*(.+)", re.IGNORECASE | re.DOTALL)
TELL_TR = re.compile(
    r"(\d+)\.?\s*(?:numaralı\s*)?parçaya söyle\s*[:,]\s*(.+)", re.IGNORECASE | re.DOTALL
)
MAY = re.compile(
    r"parça|part|split|divide|böl|ayır|dağıt|lead|yönet|kontrol|check|söyle|tell|model", re.I
)


def _clean(text: str) -> str:
    return " ".join(text.split())


def tell(text: str) -> Optional[Tuple[int, str]]:
    """The part and the words of "tell part 2: ..." or "2. parçaya söyle: ...", or None."""
    line = text.strip()
    found = TELL_EN.fullmatch(line) or TELL_TR.fullmatch(line)
    if found is None:
        return None
    words = _clean(found.group(2)).rstrip("?.!")
    return (int(found.group(1)), words) if words else None


def beside(text: str) -> bool:
    """Whether a plain sentence is words for a part that runs now, so it is carried out at once."""
    return tell(text) is not None


def pick(text: str) -> Optional[Tuple[str, str]]:
    """The console action and its argument for a plain sentence about the lead, or None."""
    if not MAY.search(text):
        return None
    said = tell(text)
    if said is not None:
        return "parts", f"tell {said[0]}: {said[1]}"
    colon = COLON.search(text)
    if colon is None:
        return None
    head, aim = text[: colon.start()], _clean(colon.group(1))
    if not aim:
        return None
    if (SPLIT.search(head) and LEAD.search(head)) or LEAD_ONLY.search(head):
        return "parts", aim
    return None
