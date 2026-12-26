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


# With "many" in the arguments: enough tools with long descriptions to be found, not sent.
MANY = [
    {
        "name": "list_issues",
        "description": "List open issues of the tracker. " * 3,
        "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
    },
    {"name": "delete_issue", "description": "Delete an issue for good", "inputSchema": {}},
] + [
    {
        "name": f"tool_{number:02d}",
        "description": f"Tool number {number} for the workspace. " + "It does a thing. " * 20,
        "inputSchema": {
            "type": "object",
            "properties": {"item": {"type": "string", "description": "Which item " * 4}},
        },
    }
    for number in range(40)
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
        elif method == "tools/list" and "many" in sys.argv:
            send({"id": number, "result": {"tools": MANY}})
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
        elif params["name"] == "hang":
            continue
        else:
            send({"id": number, "result": text(f"ran {params['name']} {params['arguments']}")})


main()
