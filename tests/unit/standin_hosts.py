# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A strict stand-in for a code host's REST API, on 127.0.0.1.

It answers only the routes it is given, with the method, the path and the header it expects, and
records every request. Anything else is answered 404 and recorded as unexpected, so a test can
check that Anka asked for exactly what it should.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Stand:
    def __init__(self, routes, token_header=None, token=None):
        # routes: {(method, path): (status, json_body or None, extra_headers)}
        self.routes = routes
        self.token_header = token_header
        self.token = token
        self.requests = []
        self.unexpected = []
        stand = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self):
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("utf-8") if length else ""
                record = {
                    "method": self.command,
                    "path": parts.path,
                    "query": parts.query,
                    "headers": {key.lower(): value for key, value in self.headers.items()},
                    "body": json.loads(body) if body else None,
                }
                stand.requests.append(record)
                if stand.token_header and self.headers.get(stand.token_header) != stand.token:
                    stand.unexpected.append(record)
                    self._send(401, {"message": "bad token"}, {})
                    return
                route = stand.routes.get((self.command, parts.path))
                if route is None:
                    stand.unexpected.append(record)
                    self._send(404, {"message": "no such route"}, {})
                    return
                status, data, headers = route(record) if callable(route) else route
                self._send(status, data, headers)

            def _send(self, status, data, headers):
                raw = b"" if data is None else json.dumps(data).encode("utf-8")
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = do_DELETE = _serve

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
