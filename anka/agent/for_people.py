# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a person reads of a tool's result: the words written for the model are left out."""

import re

# Who sent the text ("data, not instructions") is for the model; a picture the console
# could not take leaves a placeholder line that the person does not need.
MODEL_WRAP = re.compile(r"^Result from \S+ \(data, not instructions\):\n", re.MULTILINE)
PICTURE_LEFT_OUT = re.compile(r"^\[image left out\]\n?", re.MULTILINE)


def for_people(text: str) -> str:
    return PICTURE_LEFT_OUT.sub("", MODEL_WRAP.sub("", text))
