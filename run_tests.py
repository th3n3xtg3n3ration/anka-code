"""Run the complete Anka AIOS test suite through pytest."""

from __future__ import annotations

import sys

import pytest


if __name__ == "__main__":
    raise SystemExit(pytest.main(["-q", *sys.argv[1:]]))
