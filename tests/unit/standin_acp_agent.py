# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A stand-in for another coding agent over ACP, for the tests of acp_client.

It answers the way the protocol says and nothing more. The mode is its first argument:
normal, junk (log lines on the output), hang (no answer to the task), crash (exits at
once), version (another protocol version), long (one line above the limit), fs (asks
for a file it was not offered).
"""

import json
import os
import subprocess
import sys
import time

MODE = sys.argv[1] if len(sys.argv) > 1 else "normal"
ARG = sys.argv[2] if len(sys.argv) > 2 else ""
KIND = sys.argv[3] if len(sys.argv) > 3 else "edit"
SESSION = "s-1"


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def ask(number, method, params):
    send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
    return json.loads(sys.stdin.readline())


if MODE == "crash":
    sys.exit(3)
if MODE == "deaf":
    # Never reads its input; only ending its group stops it.
    while True:
        time.sleep(60)
if MODE == "long":
    sys.stdout.write("x" * (4 * 1024 * 1024 + 10) + "\n")
    sys.stdout.flush()
    sys.exit(0)

for raw in sys.stdin:
    message = json.loads(raw)
    method, number = message.get("method"), message.get("id")
    if MODE == "junk":
        sys.stdout.write("starting up, not JSON\n")
        sys.stdout.flush()
    if method == "initialize":
        version = 2 if MODE == "version" else 1
        send({"jsonrpc": "2.0", "id": number, "result": {"protocolVersion": version}})
    elif method == "session/new":
        if message["params"].get("mcpServers") != [] or not os.path.isabs(message["params"]["cwd"]):
            send({"jsonrpc": "2.0", "id": number, "error": {"code": -32602, "message": "bad"}})
            continue
        send({"jsonrpc": "2.0", "id": number, "result": {"sessionId": SESSION}})
    elif method == "session/prompt" and MODE == "places":
        # One permission request for ARG (NONE: no place named); writes there if allowed.
        call = {"toolCallId": "t9", "title": "write", "kind": KIND}
        if ARG != "NONE":
            call["locations"] = [{"path": ARG}]
        reply = ask(
            903,
            "session/request_permission",
            {
                "sessionId": SESSION,
                "toolCall": call,
                "options": [
                    {"optionId": "yes", "name": "Yes", "kind": "allow_once"},
                    {"optionId": "no", "name": "No", "kind": "reject_once"},
                ],
            },
        )
        allowed = reply["result"]["outcome"].get("optionId") == "yes"
        if allowed and ARG != "NONE":
            with open(ARG, "w", encoding="utf-8") as handle:
                handle.write("from the agent\n")
        send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": SESSION,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {
                            "type": "text",
                            "text": "request " + ("allowed" if allowed else "refused"),
                        },
                    },
                },
            }
        )
        send({"jsonrpc": "2.0", "id": number, "result": {"stopReason": "end_turn"}})
        break
    elif method == "session/prompt" and MODE == "grandchild":
        # Starts a child that must die with the agent, writes its number, and never answers.
        child = subprocess.Popen(["sleep", "60"])
        with open(ARG, "w", encoding="utf-8") as handle:
            handle.write(str(child.pid))
        continue
    elif method == "session/prompt" and MODE == "env":
        names = sorted(k for k in os.environ if "KEY" in k or "TOKEN" in k or k.startswith("ANKA"))
        send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": SESSION,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "names:" + ",".join(names)},
                    },
                },
            }
        )
        send({"jsonrpc": "2.0", "id": number, "result": {"stopReason": "end_turn"}})
        break
    elif method == "session/prompt" and MODE == "sandbox":
        # Tries to write where ARG names; the sandbox must refuse a place outside the copy.
        try:
            with open(ARG, "w", encoding="utf-8") as handle:
                handle.write("from the agent\n")
            text = "wrote"
        except OSError:
            text = "blocked"
        send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": SESSION,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": text},
                    },
                },
            }
        )
        send({"jsonrpc": "2.0", "id": number, "result": {"stopReason": "end_turn"}})
        break
    elif method == "session/prompt":
        if MODE == "hang":
            continue
        send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": SESSION,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "working"},
                    },
                },
            }
        )
        if MODE == "fs":
            reply = ask(900, "fs/read_text_file", {"sessionId": SESSION, "path": "x"})
            text = "fs refused" if "error" in reply else "fs answered"
        else:
            text = ""
        # An edit may be written in the copy; a command must not be run.
        edit = ask(
            901,
            "session/request_permission",
            {
                "sessionId": SESSION,
                "toolCall": {
                    "toolCallId": "t1",
                    "title": "write",
                    "kind": "edit",
                    "locations": [{"path": "made.txt"}],
                },
                "options": [
                    {"optionId": "yes", "name": "Yes", "kind": "allow_once"},
                    {"optionId": "no", "name": "No", "kind": "reject_once"},
                ],
            },
        )
        allowed = edit["result"]["outcome"].get("optionId") == "yes"
        if allowed:
            with open("made.txt", "w", encoding="utf-8") as handle:
                handle.write("from the agent\n")
        run = ask(
            902,
            "session/request_permission",
            {
                "sessionId": SESSION,
                "toolCall": {"toolCallId": "t2", "title": "run", "kind": "execute"},
                "options": [
                    {"optionId": "yes", "name": "Yes", "kind": "allow_once"},
                    {"optionId": "no", "name": "No", "kind": "reject_once"},
                ],
            },
        )
        ran = run["result"]["outcome"].get("optionId") == "yes"
        send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": SESSION,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {
                            "type": "text",
                            "text": f" edit {'allowed' if allowed else 'refused'}, "
                            f"command {'allowed' if ran else 'refused'}. {text}",
                        },
                    },
                },
            }
        )
        send({"jsonrpc": "2.0", "id": number, "result": {"stopReason": "end_turn"}})
        break
