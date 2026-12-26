# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A scripted language server for tests: the protocol, no analyser.

Run as ``python lsp_server.py MODE``. Lines with ``ERROR: text`` in a document give an error
diagnostic. Hover answers with the position the server received, so a test can check columns.
Modes: normal, hang (never answers), crash (exits on the first open), garbage (junk before every
answer), applyedit (asks the client to edit a file, and reports the answer), bigresult (a very
long list of locations), utf8 (says it counts columns in UTF-8), whole (a line "USES name" is an
error unless an open document has "DEFINES name"). With --lsp it reports errors only when asked.
"""

import json
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else "normal"
INPUT = sys.stdin.buffer
OUTPUT = sys.stdout.buffer
DOCS = {}
EDIT_ANSWER = {"uri": None}


def send(message):
    body = json.dumps(message).encode("utf-8")
    if MODE == "garbage":
        OUTPUT.write(b"junk that is not a header\r\n\r\n")
        OUTPUT.write(b"Content-Length: many\r\n\r\n")
    OUTPUT.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    OUTPUT.flush()


def read():
    length = None
    while True:
        line = INPUT.readline()
        if not line:
            sys.exit(0)
        if not line.strip():
            if length is not None:
                break
            continue
        if line.lower().startswith(b"content-length"):
            length = int(line.partition(b":")[2])
    return json.loads(INPUT.read(length))


def problems(text):
    found = []
    everything = "\n".join(DOCS.values())
    for number, line in enumerate(text.splitlines()):
        used = line.partition("USES ")[2]
        missing = MODE == "whole" and used and f"DEFINES {used}" not in everything
        if "ERROR:" in line or missing:
            message = line.partition("ERROR:")[2].strip() or f"no {used}"
            start = {"line": number, "character": 0}
            found.append(
                {"range": {"start": start, "end": start}, "severity": 1, "message": message}
            )
    return found


def publish(uri, text):
    if "--lsp" in sys.argv:
        return
    params = {"uri": uri, "diagnostics": problems(text)}
    send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": params})


def position_of(params):
    return params["position"]["line"], params["position"]["character"]


def main():
    while True:
        message = read()
        method = message.get("method")
        number = message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            if MODE == "hang":
                continue
            encoding = "utf-8" if MODE == "utf8" else "utf-16"
            send(
                {
                    "jsonrpc": "2.0",
                    "id": number,
                    "result": {"capabilities": {"positionEncoding": encoding}},
                }
            )
        elif method == "initialized" and MODE == "applyedit":
            edit = {"changes": {"file:///x": []}}
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 900,
                    "method": "workspace/applyEdit",
                    "params": {"edit": edit},
                }
            )
        elif method == "textDocument/didOpen":
            if MODE == "crash":
                sys.exit(3)
            doc = params["textDocument"]
            DOCS[doc["uri"]] = doc["text"]
            publish(doc["uri"], doc["text"])
        elif method == "textDocument/didChange":
            uri = params["textDocument"]["uri"]
            DOCS[uri] = params["contentChanges"][-1]["text"]
            for name in DOCS if MODE == "whole" else [uri]:
                publish(name, DOCS[name])
        elif method == "textDocument/diagnostic":
            items = problems(DOCS[params["textDocument"]["uri"]])
            send({"jsonrpc": "2.0", "id": number, "result": {"kind": "full", "items": items}})
        elif method == "textDocument/hover":
            line, character = position_of(params)
            value = f"line={line} character={character}"
            send(
                {
                    "jsonrpc": "2.0",
                    "id": number,
                    "result": {"contents": {"kind": "plaintext", "value": value}},
                }
            )
        elif method in ("textDocument/definition", "textDocument/references"):
            uri = params["textDocument"]["uri"]
            if MODE == "bigresult":
                result = [
                    {
                        "uri": uri,
                        "range": {
                            "start": {"line": n, "character": 0},
                            "end": {"line": n, "character": 1},
                        },
                    }
                    for n in range(2000)
                ]
            else:
                start = {"line": 0, "character": 0}
                result = [{"uri": uri, "range": {"start": start, "end": start}}]
                if method.endswith("references"):
                    outside = "file:///C%3A/elsewhere/other.py"
                    result.append({"uri": outside, "range": {"start": start, "end": start}})
            send({"jsonrpc": "2.0", "id": number, "result": result})
        elif method == "textDocument/documentSymbol":
            uri = params["textDocument"]["uri"]
            start, end = {"line": 0, "character": 0}, {"line": 1, "character": 0}
            child = {
                "name": "method",
                "kind": 6,
                "range": {"start": start, "end": end},
                "selectionRange": {"start": start, "end": end},
            }
            top = {
                "name": "Thing",
                "kind": 5,
                "range": {"start": start, "end": end},
                "selectionRange": {"start": start, "end": end},
                "children": [child],
            }
            send({"jsonrpc": "2.0", "id": number, "result": [top]})
        elif method == "shutdown":
            send({"jsonrpc": "2.0", "id": number, "result": None})
        elif method == "exit":
            return
        elif method is None and number == 900:
            applied = (message.get("result") or {}).get("applied")
            publish("file:///applied", f"ERROR: applied={applied}")
        elif number is not None:
            send({"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "unknown"}})


if __name__ == "__main__":
    main()
