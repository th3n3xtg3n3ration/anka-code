# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Printed text without its colours. Newer Typer brings no Click, so no test may ask Click for it."""

import re


def unstyle(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
