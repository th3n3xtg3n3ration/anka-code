# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences that start and stop the voice of the console, in English and Turkish.

They need no model: a sentence that matches runs ``/voice`` at once, as the user's own words are
the yes. Anything else goes on as before. The matching is exact, so a request about listening to a
port or a file stays a request.
"""

import re
from typing import Optional, Tuple

START = re.compile(
    r"let me (?:talk|speak)|i want to (?:talk|speak)(?: to you)?|sesle konuşmak istiyorum"
    r"|sesli konuşmak istiyorum|sesle konuş(?:mak)?(?: istiyorum)?|sesli konuş(?:mak)?"
    r"|konuşmak istiyorum|beni dinle|sesimi dinle|sesle yazmak istiyorum|sesle yaz"
    r"|listen to me",
    re.IGNORECASE,
)
STOP = re.compile(
    r"sesi kapat|sesi kapa|sesli konuşmayı (?:bırak|durdur|kapat)|sesle konuşmayı (?:bırak|durdur|kapat)"
    r"|stop listening|dinlemeyi (?:durdur|bırak|kes)|stop voice|stop the voice|let me stop talking",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    return " ".join(text.split()).rstrip("?.! ")


def pick(text: str) -> Optional[Tuple[str, str]]:
    """The voice action for a plain sentence, or None when it is not about the voice."""
    line = _clean(text)
    if START.fullmatch(line):
        return "voice_start", ""
    if STOP.fullmatch(line):
        return "voice_stop", ""
    return None
