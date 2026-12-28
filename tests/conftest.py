# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keep the test suite away from the developer's real credentials and state."""

import os
from pathlib import Path

import pytest

from anka.agent import lsp, pages, trust
from anka.cli import credentials, language
from anka.cli import shell as console
from anka.gateway import router

if os.name == "nt":  # Tests compare bytes, so line ends must be the same everywhere.

    def write_text(self, data, encoding="utf-8", errors=None, newline=None):
        return self.write_bytes(data.encode(encoding or "utf-8", errors or "strict"))

    Path.write_text = write_text

if os.environ.get("CI"):  # GitHub's machines are at times ten times slower than a person's.
    pages.START_LIMIT, pages.TIME_LIMIT = 240.0, 120.0


def pytest_collection_modifyitems(config, items):
    """ANKA_TEST_PART=1/2 runs every second test file, so that two machines share the suite."""
    part, _, parts = os.environ.get("ANKA_TEST_PART", "1/1").partition("/")
    files = sorted({str(item.path) for item in items})
    mine = set(files[int(part) - 1 :: int(parts)])
    config.hook.pytest_deselected(items=[item for item in items if str(item.path) not in mine])
    items[:] = [item for item in items if str(item.path) in mine]


PROVIDER_VARIABLES = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "ZAI_API_KEY",
    "CLOUDFLARE_API_KEY",
    "CLOUDFLARE_ACCOUNT_ID",
    "BRAVE_API_KEY",
    "TAVILY_API_KEY",
    "OLLAMA_HOST",
    "ANKA_MODEL",
    "ANKA_API_TOKEN",
    "ANKA_API_ALLOW_AUTO_APPLY",
)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch, tmp_path_factory):
    """Hide real keys, the OS keyring, and ~/.anka from every test."""
    for name in PROVIDER_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANKA_LANG", "en")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path_factory.mktemp("anka-config")))
    # Build caches of test projects would otherwise fill the developer's own cache folder.
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.getbasetemp() / "cache"))
    monkeypatch.setattr(credentials, "HAS_KEYRING", False)
    # What one test answered about a project's own files says nothing to the next one.
    monkeypatch.setattr(trust, "_decided", {})
    monkeypatch.setattr(trust, "_approved", None)
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    # The console asks its own copy whether a model is ready. The tests give it a scripted one, so
    # it is, on every machine alike; an Ollama that runs on this computer is never asked.
    monkeypatch.setattr(console, "list_local_models", lambda _host: ["gemma3:4b"])
    monkeypatch.setattr(language._Current, "code", "en")
    # A language server installed here would answer for the test projects; test_lsp sets one up.
    monkeypatch.setattr(lsp, "_program", lambda _commands, _root: None)
