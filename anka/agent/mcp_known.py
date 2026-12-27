# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Well-known MCP servers that "/mcp add NAME" and "/mcp list" know. They are made by others.

Only names and addresses that are certain are here; a server not listed is added from its command
or address. Each entry starts the program with the user's rights, as any other server does.
"""

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class Known:
    name: str
    line: str  # One line for people, in English; the console translates it.
    needs: str  # What must be in place first, in English.
    command: str = ""
    args: Tuple[str, ...] = ()
    url: str = ""
    # The words after the name are folders the server may use, and are kept as arguments.
    takes_paths: bool = False
    # Where the maker says it is; shown with the entry, so the user can check it.
    maker: str = ""


KNOWN: List[Known] = [
    Known(
        "filesystem",
        "Read and write files in the folders you name",
        "the folders, after the name",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-filesystem"),
        takes_paths=True,
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "fetch",
        "Read web pages as text",
        "nothing",
        command="uvx",
        args=("mcp-server-fetch",),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "git",
        "Read and search a git repository",
        "nothing; use it in the project folder",
        command="uvx",
        args=("mcp-server-git",),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "memory",
        "A memory of facts between sessions",
        "nothing",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-memory"),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "sequential-thinking",
        "A tool for thinking in numbered steps",
        "nothing",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-sequential-thinking"),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "time",
        "The current time and time zones",
        "nothing",
        command="uvx",
        args=("mcp-server-time",),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "everything",
        "A test server with every kind of tool, to try MCP",
        "nothing",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-everything"),
        maker="github.com/modelcontextprotocol/servers",
    ),
    Known(
        "playwright",
        "Control a browser for tests and pages",
        "a browser that Playwright installs",
        command="npx",
        args=("-y", "@playwright/mcp@latest"),
        maker="github.com/microsoft/playwright-mcp",
    ),
    Known(
        "context7",
        "Current documentation of libraries",
        "nothing",
        command="npx",
        args=("-y", "@upstash/context7-mcp"),
        maker="github.com/upstash/context7",
    ),
    Known(
        "github",
        "Issues, pull requests and code of GitHub",
        "a sign-in: anka mcp login github",
        url="https://api.githubcopilot.com/mcp/",
        maker="api.githubcopilot.com/mcp",
    ),
    Known(
        "sentry",
        "Errors and issues of Sentry",
        "a sign-in: anka mcp login sentry",
        url="https://mcp.sentry.dev/mcp",
        maker="mcp.sentry.dev",
    ),
    Known(
        "linear",
        "Issues and projects of Linear",
        "a sign-in: anka mcp login linear",
        url="https://mcp.linear.app/mcp",
        maker="mcp.linear.app",
    ),
    Known(
        "notion",
        "Pages and databases of Notion",
        "a sign-in: anka mcp login notion",
        url="https://mcp.notion.com/mcp",
        maker="mcp.notion.com",
    ),
    Known(
        "figma",
        "Designs of Figma",
        "a sign-in: anka mcp login figma",
        url="https://mcp.figma.com/mcp",
        maker="mcp.figma.com",
    ),
]


def known_entry(name: str) -> Optional[Known]:
    for entry in KNOWN:
        if entry.name == name:
            return entry
    return None
