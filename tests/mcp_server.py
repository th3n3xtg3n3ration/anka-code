"""A small MCP server for the tests; its behavior follows its arguments."""

import json
import os
import subprocess
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Repeat a text",
        "inputSchema": {
            "$schema": "x",
            "type": "object",
            "properties": {"text": {"type": "string"}, "any": True},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {"name": "fail.now"},
    {"name": "env"},
    {"name": "die"},
    {"name": "hang"},
    {"broken": True},
]


def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def text(value, **more):
    return {"content": [{"type": "text", "text": value}, {"type": "image", "data": ""}], **more}


def main():
    if "broken" in sys.argv:
        sys.exit("the token is missing")
    if "child" in sys.argv:
        child = subprocess.Popen(["sleep", "300"])
        with open(os.environ["CHILD_FILE"], "w") as handle:
            handle.write(str(child.pid))
    print("Welcome!", flush=True)  # Not a message; clients have to ignore it.
    for line in sys.stdin:
        message = json.loads(line)
        method, number = message.get("method"), message.get("id")
        if number is None or method is None:
            continue
        params = message.get("params", {})
        if method == "initialize":
            send({"id": "s1", "method": "ping"})
            send({"id": "s2", "method": "roots/list"})
            send({"id": number, "result": {"capabilities": {"tools": {}}}})
        elif method == "tools/list":
            page = {"tools": TOOLS[3:]} if params.get("cursor") else {"tools": TOOLS[:3]}
            if not params.get("cursor"):
                page["nextCursor"] = "2"
            send({"id": number, "result": page})
        elif params["name"] == "echo":
            send({"id": number, "result": text(params["arguments"]["text"])})
        elif params["name"] == "fail.now":
            send({"id": number, "result": text("it broke", isError=True)})
        elif params["name"] == "env":
            send({"id": number, "result": {"structuredContent": dict(os.environ)}})
        elif params["name"] == "die":
            sys.exit(3)


main()
