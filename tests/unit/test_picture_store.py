# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A tool server's picture: kept in memory, named to the step by its id, bytes only when asked for."""

import base64

from anka.agent import picture_store
from anka.desktop.api import _pictures_of


def _picture(name="s picture 1", raw=b"\x89PNG-test-bytes"):
    return {"name": name, "media_type": "image/png", "data": base64.b64encode(raw).decode("ascii")}


def test_the_step_gets_name_size_and_id_but_not_the_bytes():
    ref = picture_store.picture_for(_picture())
    assert set(ref) == {"id", "name", "size", "media_type"}
    assert ref["name"] == "s picture 1" and ref["size"] == len(b"\x89PNG-test-bytes")
    assert picture_store.recall(ref["id"]) == ("image/png", b"\x89PNG-test-bytes")


def test_an_id_that_is_not_one_of_ours_is_refused():
    assert picture_store.recall("../../etc/passwd") is None
    assert picture_store.recall("ABCDEF0123456789") is None
    assert picture_store.recall("0" * 16) is None


def test_only_the_last_pictures_are_kept():
    ids = [
        picture_store.remember("image/png", bytes([n]) * 4)
        for n in range(picture_store.PICTURES_KEPT + 3)
    ]
    assert picture_store.recall(ids[0]) is None
    assert picture_store.recall(ids[-1]) is not None


def test_a_step_takes_only_valid_picture_refs():
    good = picture_store.picture_for(_picture("s picture 2"))
    update = {
        "_meta": {
            "anka": {
                "pictures": [good, {"id": "../x", "name": "bad", "size": 1}, "junk"],
            }
        }
    }
    kept = _pictures_of(update)
    assert [ref["id"] for ref in kept] == [good["id"]]
    assert _pictures_of({}) == []
