# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every code file says whose it is and under which licence."""

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import headers  # noqa: E402


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="no Git")
def test_every_code_file_has_the_copyright_lines():
    missing = [path.relative_to(ROOT).as_posix() for path in headers.without_header()]
    assert not missing, "run: python tools/headers.py"


def test_the_lines_go_below_a_line_that_must_stay_first(tmp_path):
    script, page, module = tmp_path / "a.sh", tmp_path / "a.html", tmp_path / "a.py"
    script.write_bytes(b"#!/bin/sh\necho\n")
    page.write_bytes(b"<!doctype html>\n<p>\n")
    module.write_bytes(b'"""What it does."""\n')
    for path in (script, page, module):
        headers.add(path)
    assert script.read_text(encoding="utf-8").startswith("#!/bin/sh\n# Copyright 2026 ")
    assert page.read_text(encoding="utf-8").startswith("<!doctype html>\n<!-- Copyright 2026 ")
    assert module.read_text(encoding="utf-8") == headers.header(module) + '"""What it does."""\n'
