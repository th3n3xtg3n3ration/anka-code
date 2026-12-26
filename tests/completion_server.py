# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small MCP server for the tests of pictures, tool lists, roots, and timeouts."""

import base64
import json
import sys
import time

# One pixel, a valid PNG.
PNG = base64.b64encode(
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )
).decode("ascii")
NOT_A_PICTURE = base64.b64encode(b"this is text").decode("ascii")


def tool(name, read_only=False):
    item = {"name": name, "inputSchema": {"type": "object", "properties": {}}}
    if read_only:
        item["annotations"] = {"readOnlyHint": True}
    return item


LISTED = [
    tool("read", read_only=True),
    tool("write"),
    tool("picture", read_only=True),
    tool("pictures", read_only=True),
    tool("bad_picture", read_only=True),
    tool("add"),
    tool("roots", read_only=True),
    tool("hang", read_only=True),
    tool("alpha", read_only=True),
    tool("beta", read_only=True),
    tool("gamma", read_only=True),
]
LATE = tool("late", read_only=True)


def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def text(value, *extra):
    return {"content": [{"type": "text", "text": value}, *extra]}


def picture(data):
    return {"type": "image", "data": data, "mimeType": "image/png"}


def answer(number, name):
    """Return what the tool gives; roots asks the client first."""
    if name == "read":
        return text("read ok")
    if name == "write":
        return text("wrote")
    if name == "picture":
        return text("look", picture(PNG))
    if name == "pictures":
        return text("five", *[picture(PNG) for _ in range(5)])
    if name == "bad_picture":
        return text("broken", picture(NOT_A_PICTURE))
    if name == "add":
        send({"method": "notifications/tools/list_changed"})
        LISTED.append(LATE)
        return text("added")
    if name == "roots":
        send({"id": "root-1", "method": "roots/list"})
        for line in sys.stdin:
            reply = json.loads(line)
            if reply.get("id") == "root-1":
                return text(json.dumps(reply.get("result"), sort_keys=True))
        return text("no roots")
    if name == "late":
        return text("late ok")
    if name == "hang":
        time.sleep(30)
    return text(f"{name} ok")


ENDLESS = "endless" in sys.argv  # Every page of the list hands back the same cursor.


def main():
    if "slow-start" in sys.argv:
        time.sleep(3)
    for line in sys.stdin:
        message = json.loads(line)
        method, number = message.get("method"), message.get("id")
        if number is None or method is None:
            continue
        params = message.get("params", {})
        if method == "initialize":
            send({"id": number, "result": {"protocolVersion": "2025-06-18", "capabilities": {}}})
        elif method == "tools/list" and ENDLESS:
            send({"id": number, "result": {"tools": [], "nextCursor": "same"}})
        elif method == "tools/list":
            send({"id": number, "result": {"tools": list(LISTED)}})
        elif method == "tools/call":
            send({"id": number, "result": answer(number, params["name"])})


main()
