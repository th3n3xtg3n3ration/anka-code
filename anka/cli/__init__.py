# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka CLI subsystem package."""


def main() -> None:
    """Load the Typer application lazily to avoid package import cycles."""
    from anka.cli.main import main as run_main

    run_main()


__all__ = ["main"]
