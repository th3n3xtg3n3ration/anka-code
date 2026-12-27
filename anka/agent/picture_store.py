# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pictures a tool server returned, kept in memory for the window: never written to disk, never fetched."""

import base64
import hashlib
import re
from collections import OrderedDict
from typing import Dict, Optional, Tuple

# Enough for the last few results of a session; the oldest picture leaves first.
PICTURES_KEPT = 32
ID = re.compile(r"^[0-9a-f]{16}$")

_kept: "OrderedDict[str, Tuple[str, bytes]]" = OrderedDict()


def remember(media_type: str, raw: bytes) -> str:
    """Keep a picture's bytes and return the id the step carries instead of them."""
    key = hashlib.sha256(raw).hexdigest()[:16]
    _kept[key] = (media_type, raw)
    _kept.move_to_end(key)
    while len(_kept) > PICTURES_KEPT:
        _kept.popitem(last=False)
    return key


def recall(key: str) -> Optional[Tuple[str, bytes]]:
    if not isinstance(key, str) or not ID.match(key):
        return None
    return _kept.get(key)


def data_url(media_type: str, raw: bytes) -> str:
    return f"data:{media_type};base64,{base64.b64encode(raw).decode('ascii')}"


def picture_for(picture: Dict[str, str]) -> Dict[str, object]:
    """What the step and the console carry of a picture: its name, its size and its id."""
    raw = base64.b64decode(picture["data"])
    return {
        "id": remember(picture["media_type"], raw),
        "name": picture["name"],
        "size": len(raw),
        "media_type": picture["media_type"],
    }
