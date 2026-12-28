# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A stand-in for `lagari mcp` in the tests: run, runs and stop, answered from a state file.

The contract follows the maker's words: runs always answers {"ok": true, "runs": [...]}; run takes
an optional key and tokens; an error carries a fixed code in `error` and a text for people in
`detail`. The state file is named by LAGARI_STAND_IN_STATE; the mode by the argument after the
name, so a test can make the server drop the line, lack a tool or refuse.
"""

import json
import os
import sys
import time
from pathlib import Path

MODE = sys.argv[1] if len(sys.argv) > 1 else "full"
STATE = Path(os.environ.get("LAGARI_STAND_IN_STATE", "stand_in_state.json"))
AGENTS = {"writer": "Writes text", "approver-agent": "Needs a plan"}
MAX_INPUT = 256 * 1024
MAX_ANSWER = 64 * 1024
TOKEN_LIMIT = 200_000

RUN_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "agent": {"type": "string"},
        "input": {"type": "string"},
        "key": {"type": "string"},
        "tokens": {"type": "integer"},
    },
    "required": ["project", "agent", "input"],
}
RUNS_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "agent": {"type": "string"},
        "run": {"type": "string"},
        "key": {"type": "string"},
    },
    "required": ["project"],
}
STOP_SCHEMA = {
    "type": "object",
    "properties": {"project": {"type": "string"}, "run": {"type": "string"}},
    "required": ["project", "run"],
}


def load():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"runs": [], "next": 1}


def save(data):
    STATE.write_text(json.dumps(data), encoding="utf-8")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fail(code, detail, fix=""):
    return {"ok": False, "error": code, "detail": detail, "fix": fix}


def run(args, data):
    if len(args.get("input", "").encode("utf-8")) > MAX_INPUT:
        return fail("input-too-big", "The text is longer than 256 KB", "Send less text")
    if args.get("agent") not in AGENTS:
        return fail("agent-unknown", "No agent has that name", "Name an installed agent")
    tokens = args.get("tokens")
    if tokens is not None and (not isinstance(tokens, int) or tokens > TOKEN_LIMIT or tokens < 1):
        return fail(
            "tokens-too-high", "The token limit is above what the agent may spend", "Lower it"
        )
    key = args.get("key")
    if key:
        for item in data["runs"]:
            if item.get("key") == key:
                if item["agent"] != args["agent"] or item["input"] != args["input"]:
                    return fail("run-key-conflict", "This key is used for another job")
                return {"ok": True, "runs": [public(item)]}
    item = {
        "id": f"a{data['next']:07x}",  # Eight hexadecimal digits, as in Lagari.
        "key": key,
        "project": args["project"],
        "agent": args["agent"],
        "input": args["input"],
        "state": "running",
        "polls": 0,
        "tokens": tokens or TOKEN_LIMIT,
        "started": now(),
        "updated": now(),
    }
    data["next"] += 1
    data["runs"].append(item)
    if MODE == "drop-after-run":
        save(data)
        os._exit(3)  # The line breaks after the job was started.
    return {"ok": True, "runs": [public(item)]}


def public(item):
    out = {k: item[k] for k in ("id", "project", "agent", "state", "tokens", "started", "updated")}
    out["budget"] = item["tokens"]
    if item.get("key"):
        out["key"] = item["key"]
    if item["state"] in ("done", "failed") and "answer" in item:
        out["answer"] = item["answer"]
        out["answer_truncated"] = item.get("answer_truncated", False)
    if item.get("error"):
        out["error"] = item["error"]
        out["detail"] = item.get("detail", "")
    return out


def advance(item):
    # Each look at the job moves it on; the answer is the input, cut to 64 KB from the end.
    if item["state"] != "running":
        return
    item["polls"] += 1
    if item["agent"] == "approver-agent":
        item["state"], item["error"], item["detail"] = (
            "suspended",
            "run-suspended",
            "Waits for an approver",
        )
    elif item["polls"] >= 2:
        text = item["input"]
        item["answer_truncated"] = len(text.encode("utf-8")) > MAX_ANSWER
        item["answer"] = text.encode("utf-8")[-MAX_ANSWER:].decode("utf-8", "ignore")
        item["state"] = "done"
    item["updated"] = now()


def runs(args, data):
    found = []
    for item in data["runs"]:
        if item["project"] != args.get("project"):
            continue
        if args.get("key") and item.get("key") != args["key"]:
            continue
        if args.get("run") is not None and item["id"] != args["run"]:
            continue
        if args.get("agent") and item["agent"] != args["agent"]:
            continue
        advance(item)
        found.append(public(item))
    return {"ok": True, "runs": found}


def stop(args, data):
    for item in data["runs"]:
        if item["id"] == args.get("run") and item["project"] == args.get("project"):
            if item["state"] not in ("running", "suspended"):
                return fail("run-not-running", "The job is not running")
            item["state"], item["error"], item["detail"] = (
                "failed",
                "run-stopped",
                "Stopped by the token",
            )
            item["updated"] = now()
            return {"ok": True, "runs": [public(item)]}
    return fail("run-not-found", "No job of this token has that number", "Ask for the jobs first")


def text(value):
    return {
        "content": [{"type": "text", "text": json.dumps(value)}],
        "isError": value.get("ok") is False,
    }


def tools():
    listed = [
        {"name": "run", "description": "Start a job of an agent", "inputSchema": RUN_SCHEMA},
        {
            "name": "runs",
            "description": "Ask for jobs",
            "inputSchema": RUNS_SCHEMA,
            "annotations": {"readOnlyHint": True},
        },
        {"name": "stop", "description": "Stop one of your jobs", "inputSchema": STOP_SCHEMA},
        {
            "name": "state",
            "description": "What is in your cloud",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]
    if MODE == "no-run":
        listed = [item for item in listed if item["name"] != "run"]
    return listed


def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def main():
    for line in sys.stdin:
        message = json.loads(line)
        method, ident = message.get("method"), message.get("id")
        if ident is None:
            continue
        if method == "initialize":
            send(
                {
                    "id": ident,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}, "resources": {}},
                        "serverInfo": {"name": "lagari", "version": "stand-in"},
                    },
                }
            )
        elif method == "tools/list":
            send({"id": ident, "result": {"tools": tools()}})
        elif method == "resources/list":
            resources = [
                {"uri": f"agent://{name}", "name": name, "description": about}
                for name, about in AGENTS.items()
            ]
            send({"id": ident, "result": {"resources": resources}})
        elif method == "tools/call":
            params = message["params"]
            args = params.get("arguments") or {}
            data = load()
            if MODE == "lose-first-run" and params["name"] == "run" and not data.get("lost"):
                # The answer is lost before anything starts: the server stays up, nothing is there.
                data["lost"] = True
                save(data)
                send({"id": ident, "error": {"code": -32000, "message": "line lost"}})
                continue
            if params["name"] == "run":
                result = run(args, data)
            elif params["name"] == "runs":
                result = runs(args, data)
            elif params["name"] == "stop":
                result = stop(args, data)
            elif params["name"] == "state":
                result = {
                    "ok": True,
                    "projects": ["shop"],
                    "resources": [
                        {"kind": "agent", "name": name, "description": about}
                        for name, about in AGENTS.items()
                    ],
                }
            else:
                result = fail("unknown-tool", "No such tool")
            save(data)
            send({"id": ident, "result": text(result)})
        else:
            send({"id": ident, "error": {"code": -32601, "message": "not here"}})


if __name__ == "__main__":
    main()
