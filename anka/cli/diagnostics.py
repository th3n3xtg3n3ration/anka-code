# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Installation checks shared by `anka doctor` and the console."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from rich.console import Console
from rich.markup import escape

from anka.agent.danger import ADMIN_LINE, started_as_admin
from anka.cli import free_notes
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.execution.isolation import isolation_available
from anka.execution.process import WINDOWS
from anka.gateway import free
from anka.gateway.router import load_endpoints
from anka.models.adapters.compatible import list_endpoint_models
from anka.models.adapters.local_ollama import list_local_models

Check = Tuple[bool, str, str]

UNTESTED = "Unavailable: changes cannot be tested before applying" + (
    "; install Anka inside WSL for that" if WINDOWS else ""
)


ONLY_TESTS = "Available for Python tests; commands and other tests run only with your approval"


def run_checks(workspace: Path, credentials: CredentialManager) -> List[Check]:
    """Return (healthy, title, detail) for everything Anka depends on."""
    checks: List[Check] = [
        (True, "Python", ".".join(str(part) for part in sys.version_info[:3])),
        (True, "Workspace", str(workspace)),
    ]
    if started_as_admin():
        checks.append((False, t("Account"), t(ADMIN_LINE)))
    git = shutil.which("git")
    if git is None:
        checks.append((False, "Git", "Not installed"))
    else:
        inside = subprocess.run(
            [git, "rev-parse", "--is-inside-work-tree"],
            cwd=workspace,
            capture_output=True,
            timeout=5,
            check=False,
        )
        detected = inside.returncode == 0
        checks.append(
            (
                detected,
                "Git repository",
                "Detected" if detected else "Not detected (run `git init`)",
            )
        )
    sandbox = isolation_available()
    checks.append(
        (
            sandbox,
            "Test sandbox",
            (ONLY_TESTS if WINDOWS else "Available") if sandbox else UNTESTED,
        )
    )
    providers = credentials.list_configured_providers()
    endpoints = load_endpoints()
    for name, endpoint in endpoints.items():
        count = len(list_endpoint_models(endpoint))
        detail = t("{url} · {count} models", url=endpoint.url, count=count)
        checks.append((bool(count), name, detail if count else endpoint.url))
    free_items = free.states(credentials.load_credentials())
    # Without a free source, another provider is no fault.
    fine = free_notes.usable(free_items) or bool(providers or endpoints)
    checks.append((fine, "Free models", free_notes.summary(free_items)))
    local = list_local_models(credentials.load_credentials().ollama_host)
    checks.append(
        (
            bool(providers or local or endpoints),
            "Model providers",
            ", ".join(
                [*endpoints, *providers]
                + ([t("local ({count} models)", count=len(local))] if local else [])
            )
            or t("Not configured (run `anka login --provider openrouter`)"),
        )
    )
    return checks


def render_checks(console: Console, checks: List[Check]) -> None:
    """Print one line per check."""
    for healthy, title, detail in checks:
        mark = "[green]✓[/green]" if healthy else "[yellow]![/yellow]"
        console.print(f"{mark} [bold]{t(title)}:[/bold] {escape(t(detail))}")
