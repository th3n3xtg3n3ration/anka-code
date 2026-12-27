# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small MCP server that asks the user something in the middle of a call (elicitation)."""

import json
import sys

TOOLS = [
    {"name": "ask", "description": "Ask the user for a name and a colour", "inputSchema": {}},
    {"name": "secret", "description": "Ask the user for a password", "inputSchema": {}},
]
FORM = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Your name"},
        "colour": {"type": "string", "enum": ["red", "blue"]},
    },
    "required": ["name"],
}
SECRET = {"type": "object", "properties": {"password": {"type": "string"}}}


def send(message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def ask(schema, identifier):
    """Send the question and wait for the answer to it; other lines are not needed here."""
    send(
        {
            "id": identifier,
            "method": "elicitation/create",
            "params": {"message": "Who are you?", "requestedSchema": schema},
        }
    )
    while True:
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)
        message = json.loads(line)
        if message.get("id") == identifier and "result" in message:
            return message["result"]


while True:
    line = sys.stdin.readline()
    if not line:
        break
    message = json.loads(line)
    if "id" not in message:
        continue  # Notifications need no answer.
    method = message.get("method")
    if method == "initialize":
        send(
            {
                "id": message["id"],
                "result": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ask", "version": "1"},
                },
            }
        )
    elif method == "tools/list":
        send({"id": message["id"], "result": {"tools": TOOLS}})
    elif method == "tools/call":
        name = message["params"]["name"]
        if name == "ask":
            answer = ask(FORM, 900)
        else:
            answer = ask(SECRET, 901)
        send(
            {
                "id": message["id"],
                "result": {"content": [{"type": "text", "text": json.dumps(answer)}]},
            }
        )
    else:
        send({"id": message["id"], "error": {"code": -32601, "message": "Not supported"}})
