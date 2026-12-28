# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Language servers: what the code means, asked of the servers already on this computer.

A server starts on first need, inside the sandbox the linters use, and is given up for the session
when it fails or hangs. Anka never installs one, and a program inside the project folder is not
taken for a server. A server's requests that would change files are refused.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import ntpath
import os
import posixpath
import queue
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit

from anka.cli.config.manager import ConfigManager
from anka.cli.language import t
from anka.execution.isolation import SandboxedProcess, commands_isolated, start_isolated
from anka.execution.validation import split_command
from anka.workspace import config_root

START_SECONDS = 20.0
ANSWER_SECONDS = 15.0
# Diagnostics come after an edit, and the server is quiet for this long before we believe them.
DIAGNOSTICS_SECONDS = 15.0
QUIET_SECONDS = 1.0
MAX_RESULTS = 30
MAX_SYMBOLS = 200
MAX_CHECK_FILES = 20
# Servers check open files only, so those that use a changed file are opened with it.
MAX_RELATED = 10
# Once the changed files are checked, how long to wait for word about the others.
RELATED_SECONDS = 2.0
MAX_REPORTED = 20
# The server may not know where the project's packages are, so these say little about the code.
UNKNOWN_PACKAGE = re.compile(
    r"import .* could not be resolved|cannot find module|could not import|unresolved import", re.I
)
MAX_FILE_BYTES = 1_000_000
MAX_BODY_BYTES = 64_000_000
MAX_HEADER_BYTES = 4_096
MAX_BAD_MESSAGES = 50
MAX_FOLDERS = 2_000
HOVER_CHARS = 2_000
SKIPPED_FOLDERS = {"node_modules", "venv", "build", "dist", "target", "__pycache__"}
ACTIONS = ("definition", "references", "hover", "symbols")
SYMBOL_KINDS = (
    "file", "module", "namespace", "package", "class", "method", "property", "field",
    "constructor", "enum", "interface", "function", "variable", "constant", "string", "number",
    "boolean", "array", "object", "key", "null", "enum member", "struct", "event", "operator",
    "type parameter",
)  # fmt: skip
LANGUAGE_IDS = {
    ".py": "python", ".pyi": "python", ".ts": "typescript", ".mts": "typescript",
    ".cts": "typescript", ".tsx": "typescriptreact", ".js": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".jsx": "javascriptreact", ".go": "go", ".rs": "rust", ".c": "c",
    ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp",
}  # fmt: skip
CODE_LOOKUP_SPEC: Dict[str, Any] = {
    "name": "code_lookup",
    "description": "Ask the project's language server. definition: where a symbol is defined; "
    "references: where it is used; hover: its type and docs; symbols: the functions and classes "
    "of a file. Give the path and the symbol name; give line when the name appears more than once.",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "path": {"type": "string", "description": "A file of the project"},
            "symbol": {"type": "string", "description": "One name, such as parse_config"},
            "line": {"type": "integer", "description": "The line where the name appears"},
        },
        "required": ["action", "path"],
    },
}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_LINE_END = re.compile(r"\r\n|\r|\n")


class ServerFailure(Exception):
    """A server that did not do its job; it is given up for the session."""


class LookupFailure(Exception):
    """A lookup that cannot be answered; the message is for the model."""


@dataclass(frozen=True)
class ServerSpec:
    name: str
    # Programs to try in order; the first one installed outside the project wins.
    commands: Tuple[Tuple[str, ...], ...]
    extensions: Tuple[str, ...]


KNOWN_SERVERS: Tuple[ServerSpec, ...] = (
    ServerSpec(
        "python",
        (("pyright-langserver", "--stdio"), ("basedpyright-langserver", "--stdio"), ("pylsp",)),
        (".py", ".pyi"),
    ),
    ServerSpec(
        "typescript",
        (("typescript-language-server", "--stdio"),),
        (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"),
    ),
    ServerSpec("go", (("gopls",),), (".go",)),
    ServerSpec("rust", (("rust-analyzer",),), (".rs",)),
    ServerSpec("clangd", (("clangd",),), (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh")),
)


def server_specs(settings: Mapping[str, Any]) -> List[ServerSpec]:
    """The known servers, minus those switched off, with the user's own added or replaced."""
    specs = {spec.name: spec for spec in KNOWN_SERVERS}
    for name, entry in settings.items():
        if entry is False:
            specs.pop(name, None)
            continue
        command = tuple(split_command(entry.command))
        if not command:
            continue
        extensions = tuple(item.lower() for item in entry.extensions)
        specs[name] = ServerSpec(name, (command,), extensions)
    return list(specs.values())


def project_extensions(root: Path) -> Set[str]:
    """The file endings of the project; a bounded walk that skips what is not the code."""
    found: Set[str] = set()
    folders = 0
    for _current, names, files in os.walk(root):
        names[:] = [name for name in names if not name.startswith(".")]
        names[:] = [name for name in names if name not in SKIPPED_FOLDERS]
        found.update(Path(name).suffix.lower() for name in files)
        folders += 1
        if folders >= MAX_FOLDERS:
            break
    return found


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


# The language, and the line that installs its server: text for the user, never run by Anka.
INSTALL: Dict[str, Tuple[str, str]] = {
    "python": ("Python", "pip install pyright"),
    "typescript": (
        "TypeScript and JavaScript",
        "npm install -g typescript typescript-language-server",
    ),
    "go": ("Go", "go install golang.org/x/tools/gopls@latest"),
    "rust": ("Rust", "rustup component add rust-analyzer"),
    "clangd": ("C and C++", "brew install llvm (macOS) or apt install clangd (Linux)"),
}
# The projects that were told once; a file of the settings folder, so a restart does not say it again.
TOLD_FILE = "lsp-told.json"


def _told(root: Path) -> bool:
    try:
        told = json.loads((config_root() / TOLD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(told, list) and _digest(root) in told


def _mark_told(root: Path) -> None:
    path = config_root() / TOLD_FILE
    try:
        told = json.loads(path.read_text(encoding="utf-8"))
        told = told if isinstance(told, list) else []
    except (OSError, ValueError):
        told = []
    told = sorted({*told, _digest(root)})
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(told), encoding="utf-8")
    except OSError:
        pass  # Saying it again next time is harmless; failing the tools is not.


def _digest(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()


def _program(commands: Tuple[Tuple[str, ...], ...], root: Path) -> Optional[List[str]]:
    """The first installed program of the alternatives, unless it lies inside the project."""
    for command in commands:
        found = shutil.which(command[0])
        if found is None or _inside(Path(found), root):
            continue
        return [found, *command[1:]]
    return None


def _typescript(program: Optional[List[str]], root: Path) -> Tuple[Optional[List[str]], str]:
    """How to start a TypeScript server, and the tsserver.js it should use, if it needs telling.

    typescript-language-server works with TypeScript up to 6; from 7 on, tsc is a server itself.
    """
    compiler = _program((("tsc", "--lsp", "--stdio"),), root)
    package = Path(compiler[0]).resolve().parent.parent if compiler else None
    if program:
        places = [
            folder / "node_modules" / "typescript" for folder in Path(program[0]).resolve().parents
        ]
        for place in [*places, *([package] if package else [])]:
            library = place / "lib" / "tsserver.js"
            if library.is_file() and not _inside(library, root):
                return program, str(library)
        if (root / "node_modules" / "typescript" / "lib" / "tsserver.js").is_file():
            return program, ""  # The server finds the project's own; it runs in the sandbox.
    try:
        about = json.loads((package / "package.json").read_text(encoding="utf-8"))
        if int(str(about["version"]).partition(".")[0]) >= 7:
            return compiler, ""
    except (AttributeError, TypeError, OSError, ValueError, KeyError):
        pass  # No tsc, or something else of that name.
    return None, ""


def relative_of(uri: str, root: str) -> Optional[str]:
    """The project path of a file URI, or None when it is another file.

    Windows URIs come as file:///C:/... or with an encoded colon, such as file:///c%3A/...
    """
    parts = urlsplit(uri)
    if parts.scheme != "file":
        return None
    text = unquote(parts.path)
    if re.match(r"^/[A-Za-z]:", text):
        text = text[1:]
    module = ntpath if re.match(r"^[A-Za-z]:", text) else posixpath
    base = module.normcase(module.normpath(root))
    target = module.normcase(module.normpath(text))
    if not target.startswith(base.rstrip("\\/") + module.sep):
        return None
    return module.relpath(module.normpath(text), module.normpath(root)).replace("\\", "/")


def locate(text: str, symbol: str, line: Optional[int]) -> Tuple[int, int]:
    """Line and character index of a name: the first place, or the one on the given line."""
    name = symbol.split(".")[-1]
    pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")
    lines = split_lines(text)
    if line is not None:
        if not 1 <= line <= len(lines):
            raise LookupFailure(f"line {line} is not in the file")
        found = pattern.search(lines[line - 1])
        if found is None:
            raise LookupFailure(f"{symbol} is not on line {line}")
        return line - 1, found.start()
    for number, current in enumerate(lines):
        found = pattern.search(current)
        if found is not None:
            return number, found.start()
    raise LookupFailure(f"{symbol} is not in the file")


def column(line_text: str, index: int, encoding: str) -> int:
    """The column a server counts for a character index; UTF-16 unless it said otherwise."""
    if encoding == "utf-8":
        return len(line_text[:index].encode("utf-8"))
    if encoding == "utf-32":
        return index
    return len(line_text[:index].encode("utf-16-le")) // 2


def split_lines(text: str) -> List[str]:
    """Lines as a server counts them: only \\n, \\r\\n and \\r end one."""
    return _LINE_END.split(text)


def _plain(text: str) -> str:
    return _CONTROL.sub(" ", text).strip()


def _key(diagnostic: Dict[str, Any]) -> str:
    """A problem without its numbers, since lines move when code is added above it."""
    return re.sub(r"\d+", "", str(diagnostic.get("message", ""))).strip()


def _is_error(diagnostic: Dict[str, Any]) -> bool:
    return diagnostic.get("severity", 1) == 1


def encode_message(message: Dict[str, Any]) -> bytes:
    body = json.dumps(message, ensure_ascii=False).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def read_message(stream: Any) -> Optional[Dict[str, Any]]:
    """One message of the Language Server Protocol; None at the end of the output.

    Lines before the headers are skipped. A message that cannot be read raises ValueError,
    and the body is always read in full first, so the next message still starts in place.
    """
    length: Optional[int] = None
    while True:
        line = stream.readline(MAX_HEADER_BYTES)
        if not line:
            return None
        if not line.endswith(b"\n"):
            if len(line) >= MAX_HEADER_BYTES:
                raise ValueError("a header line is too long")
            return None
        if not line.strip():
            if length is not None:
                break
            continue
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            try:
                length = int(value.strip())
            except ValueError as exc:
                raise ValueError("a bad length") from exc
            if not 0 <= length <= MAX_BODY_BYTES:
                raise ValueError("a length that is too large")
    body = b""
    while len(body) < length:  # A pipe may give the body in pieces.
        piece = stream.read(length - len(body))
        if not piece:
            return None
        body += piece
    try:
        message = json.loads(body.decode("utf-8"))
    except ValueError as exc:
        raise ValueError("a body that is not JSON") from exc
    if not isinstance(message, dict):
        raise ValueError("a message that is not an object")
    return message


class Connection:
    """JSON-RPC over the pipes of one server; reading and writing run in their own threads."""

    def __init__(
        self,
        reader: Any,
        writer: Any,
        loop: asyncio.AbstractEventLoop,
        on_notice: Callable[[str, Dict[str, Any]], None],
        on_request: Callable[[str, Dict[str, Any]], Tuple[Any, Optional[Dict[str, Any]]]],
        on_end: Callable[[str], None],
    ) -> None:
        self.reader, self.writer, self.loop = reader, writer, loop
        self.on_notice, self.on_request, self.on_end = on_notice, on_request, on_end
        self.pending: Dict[int, asyncio.Future] = {}
        self.next_number = 1
        self.outbox: "queue.Queue[Optional[bytes]]" = queue.Queue()
        self.closing = False
        threading.Thread(target=self._read, name="anka-lsp-read", daemon=True).start()
        threading.Thread(target=self._write, name="anka-lsp-write", daemon=True).start()

    def request(self, method: str, params: Dict[str, Any]) -> asyncio.Future:
        number = self.next_number
        self.next_number += 1
        future = self.loop.create_future()
        self.pending[number] = future
        self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        return future

    def notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def close(self) -> None:
        if self.closing:
            return
        self.closing = True
        self.outbox.put(None)

    def _send(self, message: Dict[str, Any]) -> None:
        if not self.closing:
            self.outbox.put(encode_message(message))

    def _write(self) -> None:
        while True:
            data = self.outbox.get()
            if data is None:
                return
            try:
                self.writer.write(data)
                self.writer.flush()
            except (OSError, ValueError):
                return

    def _read(self) -> None:
        reason, bad = "stopped", 0
        try:
            while True:
                try:
                    message = read_message(self.reader)
                except ValueError:
                    bad += 1
                    if bad > MAX_BAD_MESSAGES:
                        reason = "sent too much that is not the protocol"
                        break
                    continue
                if message is None:
                    reason = "exited"
                    break
                self.loop.call_soon_threadsafe(self._dispatch, message)
        except (OSError, ValueError, RuntimeError):
            pass
        try:
            self.loop.call_soon_threadsafe(self._ended, reason)
        except RuntimeError:  # The loop has ended already.
            pass

    def _ended(self, reason: str) -> None:
        if self.closing:
            return
        self.closing = True
        for future in self.pending.values():
            if not future.done():
                future.set_exception(ServerFailure(reason))
        self.pending.clear()
        self.outbox.put(None)
        self.on_end(reason)

    def _dispatch(self, message: Dict[str, Any]) -> None:
        if "method" in message:
            params = message.get("params") or {}
            if "id" not in message:
                self.on_notice(message["method"], params)
                return
            try:
                result, error = self.on_request(message["method"], params)
            except Exception as exc:  # A bad request must not stop the reader.
                result, error = None, {"code": -32603, "message": str(exc)}
            reply: Dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
            reply.update({"error": error} if error else {"result": result})
            self._send(reply)
            return
        future = self.pending.pop(message.get("id"), None)
        if future is None or future.done():
            return
        if "error" in message:
            future.set_exception(ServerFailure(str(message["error"].get("message", "error"))))
        else:
            future.set_result(message.get("result"))


INIT_PARAMS: Dict[str, Any] = {
    "processId": None,
    "capabilities": {
        # Nothing here may change a file: edits come back as refused, see _on_request.
        "workspace": {"applyEdit": False, "configuration": False, "workspaceFolders": True},
        "textDocument": {
            "publishDiagnostics": {"relatedInformation": False},
            "definition": {"linkSupport": True},
            "references": {},
            "hover": {"contentFormat": ["plaintext", "markdown"]},
            "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
        },
        "general": {"positionEncodings": ["utf-8", "utf-16", "utf-32"]},
    },
}


class LspServer:
    """One running server, and the documents Anka has opened in it."""

    def __init__(
        self,
        name: str,
        program: List[str],
        root: Path,
        hidden: Callable[[], List[Path]],
        launch: Callable[[List[str], Path, List[Path], Path], SandboxedProcess],
        on_failure: Callable[[str, str], None],
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.options = options
        # Whether it reports errors only when asked, as TypeScript's own server does.
        self.pull = "--lsp" in program
        self.name, self.program, self.root = name, program, root
        self.hidden, self.launch, self.on_failure = hidden, launch, on_failure
        self.docs: Dict[str, Tuple[int, str]] = {}
        self.diagnostics: Dict[str, List[Dict[str, Any]]] = {}
        # Each publication gets a number; a check waits for numbers after its own edit.
        self.counter = 0
        self.stamp: Dict[str, int] = {}
        self.last_publish = 0.0
        self.encoding = "utf-16"
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.ready = False
        self.dead = False
        self.closing = False
        self.process: Optional[SandboxedProcess] = None
        self.connection: Optional[Connection] = None
        self.scratch: Optional[str] = None

    def uri(self, relative: str) -> str:
        return (self.root / relative).as_uri()

    async def ensure(self) -> bool:
        loop = asyncio.get_running_loop()
        if self.ready and self.loop is not loop:
            # Its reader belongs to a loop that has ended; start it again in this one.
            self.close()
            self.dead = False
            self.docs.clear()
            self.diagnostics.clear()
        if self.dead:
            return False
        if self.ready:
            return True
        self.loop = loop
        try:
            await asyncio.wait_for(self._start(), START_SECONDS)
        except asyncio.TimeoutError:
            self.fail("it did not answer in time")
        except asyncio.CancelledError:  # Its run ended first; the next one starts it anew.
            self.close()
            self.dead = False
            raise
        except ServerFailure as exc:
            self.fail(str(exc))
        except (OSError, RuntimeError) as exc:
            self.fail(f"it could not start: {exc}")
        return self.ready

    async def _start(self) -> None:
        self.scratch = tempfile.mkdtemp(prefix="anka-lsp-")
        self.process = self.launch(self.program, self.root, list(self.hidden()), Path(self.scratch))
        self.connection = Connection(
            self.process.stdout,
            self.process.stdin,
            self.loop,
            self._on_notice,
            self._on_request,
            self._on_end,
        )
        params = dict(INIT_PARAMS)
        params["rootUri"] = self.root.as_uri()
        if self.pull:
            capabilities = dict(params["capabilities"])
            capabilities["textDocument"] = {**capabilities["textDocument"], "diagnostic": {}}
            params["capabilities"] = capabilities
        if self.options:
            params["initializationOptions"] = self.options
        params["workspaceFolders"] = [{"uri": self.root.as_uri(), "name": self.root.name}]
        answer = await self._ask("initialize", params)
        capabilities = (answer or {}).get("capabilities") or {}
        self.encoding = str(capabilities.get("positionEncoding") or "utf-16")
        self.connection.notify("initialized", {})
        self.ready = True

    async def _ask(self, method: str, params: Dict[str, Any]) -> Any:
        assert self.connection is not None
        try:
            return await asyncio.wait_for(self.connection.request(method, params), ANSWER_SECONDS)
        except asyncio.TimeoutError as exc:
            raise ServerFailure("it did not answer in time") from exc

    def sync(self, relative: str, text: str) -> bool:
        """Make the server's copy of a file the given text; True when a message was sent."""
        assert self.connection is not None
        uri = self.uri(relative)
        if uri not in self.docs:
            language = LANGUAGE_IDS.get(Path(relative).suffix.lower(), "plaintext")
            self.docs[uri] = (1, text)
            item = {"uri": uri, "languageId": language, "version": 1, "text": text}
            self.connection.notify("textDocument/didOpen", {"textDocument": item})
            return True
        version, current = self.docs[uri]
        if current == text:
            return False
        self.docs[uri] = (version + 1, text)
        self.connection.notify(
            "textDocument/didChange",
            {"textDocument": {"uri": uri, "version": version + 1}, "contentChanges": [{"text": text}]},
        )  # fmt: skip
        return True

    async def ask_diagnostics(self, uris: Set[str]) -> None:
        for uri in sorted(uris):
            answer = await self._ask("textDocument/diagnostic", {"textDocument": {"uri": uri}})
            items = (answer or {}).get("items")
            if isinstance(items, list):  # Otherwise nothing changed since the last answer.
                notice = {"uri": uri, "diagnostics": items}
                self._on_notice("textDocument/publishDiagnostics", notice)

    async def settle(self, uris: Set[str], since: int, hoped: Set[str]) -> bool:
        """Wait until each URI has new diagnostics and the server has been quiet a moment.

        ``hoped`` are files that it may or may not speak about again; they get a little time.
        """
        deadline = time.monotonic() + DIAGNOSTICS_SECONDS
        enough: Optional[float] = None
        while True:
            if self.dead:
                return False
            waiting = [uri for uri in uris if self.stamp.get(uri, 0) <= since]
            quiet = time.monotonic() - self.last_publish >= QUIET_SECONDS
            if not waiting:
                enough = enough or time.monotonic() + RELATED_SECONDS
                open_ones = [uri for uri in hoped if self.stamp.get(uri, 0) <= since]
                if quiet and (not open_ones or time.monotonic() >= enough):
                    return True
            if time.monotonic() >= deadline:
                return not waiting
            await asyncio.sleep(0.05)

    async def request(self, method: str, params: Dict[str, Any]) -> Any:
        return await self._ask(method, params)

    def _on_notice(self, method: str, params: Dict[str, Any]) -> None:
        if method != "textDocument/publishDiagnostics" or not isinstance(params, dict):
            return
        uri = params.get("uri")
        items = params.get("diagnostics")
        if not isinstance(uri, str) or not isinstance(items, list):
            return
        self.diagnostics[uri] = [item for item in items if isinstance(item, dict)]
        self.counter += 1
        self.stamp[uri] = self.counter
        self.last_publish = time.monotonic()

    def _on_request(self, method: str, params: Dict[str, Any]) -> Tuple[Any, Optional[Dict]]:
        """Answer the server's questions; none that would change a file is allowed."""
        if method == "workspace/applyEdit":
            reason = "Anka does not let a language server change files"
            return {"applied": False, "failureReason": reason}, None
        if method == "workspace/workspaceFolders":
            return [{"uri": self.root.as_uri(), "name": self.root.name}], None
        if method == "workspace/configuration":
            return [None for _item in params.get("items", [])], None
        if method == "window/showDocument":
            return {"success": False}, None
        if method in {
            "client/registerCapability",
            "client/unregisterCapability",
            "window/workDoneProgress/create",
            "window/showMessageRequest",
        }:
            return None, None
        return None, {"code": -32601, "message": f"Anka does not answer {method}"}

    def _on_end(self, reason: str) -> None:
        self.fail(reason)

    def fail(self, reason: str) -> None:
        """Give the server up for the session, once; the owner tells the user."""
        if self.dead:
            return
        self.dead = True
        self.ready = False
        self.on_failure(self.name, reason)
        self.close()

    def close(self) -> None:
        self.dead = True
        self.ready = False
        connection, self.connection = self.connection, None
        process, self.process = self.process, None
        scratch, self.scratch = self.scratch, None
        if connection is not None:
            connection.close()
        if process is not None:
            process.stop()
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


def _sandboxed_launch(
    program: List[str], root: Path, hidden: List[Path], scratch: Path
) -> SandboxedProcess:
    return start_isolated(program, root, scratch, hidden=hidden)


def _configured(root: Path) -> Mapping[str, Any]:
    """The user's own servers from the global settings; a broken file must not stop the tools."""
    try:
        return ConfigManager(root).load_config().lsp
    except Exception:  # The settings screen reports the problem where the user looks.
        return {}


def _text_of(root: Path, relative: str) -> str:
    return (root / relative).read_bytes().decode("utf-8", errors="replace")


def _locations(result: Any) -> List[Tuple[str, int]]:
    """Locations of a definition or reference answer, as (URI, zero-based line)."""
    items = [result] if isinstance(result, dict) else result
    if not isinstance(items, list):
        return []
    found: List[Tuple[str, int]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            if "targetUri" in item:
                rng = item.get("targetSelectionRange") or item["targetRange"]
                found.append((item["targetUri"], rng["start"]["line"]))
            else:
                found.append((item["uri"], item["range"]["start"]["line"]))
        except (KeyError, TypeError):
            continue
    return found


def _hover_text(result: Any) -> str:
    contents = (result or {}).get("contents") if isinstance(result, dict) else None
    parts = contents if isinstance(contents, list) else [contents]
    texts = []
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and isinstance(part.get("value"), str):
            texts.append(part["value"])
    return "\n\n".join(texts).strip()[:HOVER_CHARS]


def _symbol_lines(result: Any, wanted: str) -> List[str]:
    """Functions, classes and the like of a file, nested as the server nested them."""
    lines: List[str] = []

    def walk(items: Any, depth: int) -> None:
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or len(lines) >= MAX_SYMBOLS:
                continue
            try:
                if "location" in item:
                    start = item["location"]["range"]["start"]["line"]
                else:
                    start = item["range"]["start"]["line"]
            except (KeyError, TypeError):
                continue
            name = str(item.get("name", ""))
            kind = item.get("kind")
            label = SYMBOL_KINDS[kind - 1] if isinstance(kind, int) and 0 < kind <= 26 else "symbol"
            if not wanted or wanted in name:
                lines.append(f"{start + 1}: {'  ' * depth}{label} {_plain(name)}")
            walk(item.get("children"), depth + 1)

    walk(result, 0)
    return lines


class LanguageServers:
    """The language servers of one project and session."""

    # Whether a missing server is told: only in the console. An editor brings its own servers, and
    # there or in a script the line would stand in the middle of the answer.
    says_missing = False

    def __init__(
        self,
        root: Path,
        notice: Callable[[str], None],
        settings: Optional[Mapping[str, Any]] = None,
        hidden: Callable[[], List[Path]] = lambda: [],
        readable: Callable[[str], bool] = lambda _relative: True,
        sandboxed: Callable[[], bool] = commands_isolated,
        launch: Callable[[List[str], Path, List[Path], Path], SandboxedProcess] = _sandboxed_launch,
        users: Callable[[str], List[str]] = lambda _relative: [],
        naming: Callable[[str], List[str]] = lambda _symbol: [],
    ) -> None:
        # Files that seem to use a file, and files that hold a name.
        self.users = users
        self.naming = naming
        self._options: Dict[str, Dict[str, Any]] = {}
        self.root = root.resolve()
        self.notice = notice
        self.settings = settings
        self.hidden = hidden
        self.readable = readable
        self.sandboxed = sandboxed
        self.launch = launch
        self._found: Optional[List[Tuple[ServerSpec, List[str]]]] = None
        self._servers: Dict[str, LspServer] = {}
        self._gave_up: Set[str] = set()
        self._warming: Optional[asyncio.Task] = None
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None

    def offered(self) -> bool:
        """Whether a server for a language of this project is installed and usable."""
        return any(spec.name not in self._gave_up for spec, _program in self._candidates())

    def _candidates(self) -> List[Tuple[ServerSpec, List[str]]]:
        """Servers installed outside the project for a language the project uses; found once."""
        if self._found is None:
            self._found = []
            if self.sandboxed():
                specs = server_specs(
                    self.settings if self.settings is not None else _configured(self.root)
                )
                extensions = project_extensions(self.root)
                missing: List[str] = []
                for spec in specs:
                    program = _program(spec.commands, self.root)
                    if spec in KNOWN_SERVERS and spec.name == "typescript":
                        program, library = _typescript(program, self.root)
                        if library:
                            self._options[spec.name] = {"tsserver": {"path": library}}
                    if program is not None and extensions & set(spec.extensions):
                        self._found.append((spec, program))
                    elif (
                        program is None
                        and spec.name in INSTALL
                        and extensions & set(spec.extensions)
                    ):
                        missing.append(spec.name)
                self._say_missing(missing)
        return self._found

    def _say_missing(self, names: List[str]) -> None:
        """Once per project: which language server is missing, what it would give, and the line that
        installs it. Anka never installs one itself."""
        if not self.says_missing or not names or _told(self.root):
            return
        for name in names:
            language, command = INSTALL[name]
            self.notice(
                t(
                    "The {language} language server is not installed, so Anka cannot find definitions and references in {language} code. To install it, run: {command}. Anka does not install it.",
                    language=language,
                    command=command,
                )
            )
        _mark_told(self.root)

    def _for(self, relative: str) -> Optional[Tuple[ServerSpec, List[str]]]:
        suffix = Path(relative).suffix.lower()
        for spec, program in self._candidates():
            if spec.name not in self._gave_up and suffix in spec.extensions:
                return spec, program
        return None

    def _server(self, spec: ServerSpec, program: List[str]) -> LspServer:
        if spec.name not in self._servers:
            self._servers[spec.name] = LspServer(
                spec.name,
                program,
                self.root,
                self.hidden,
                self.launch,
                self._failed,
                self._options.get(spec.name),
            )
        return self._servers[spec.name]

    def _failed(self, name: str, reason: str) -> None:
        self._gave_up.add(name)
        if any(spec.name == name and spec in KNOWN_SERVERS for spec, _program in self._found or []):
            return  # Anka found it by itself: the user did not ask for it, and the work goes on.
        text = "{name} language server gave up: {reason}; Anka does not use it in this session"
        self.notice(t(text, name=name, reason=reason))

    def warm(self, relative: str) -> None:
        """Start the server of a file that is about to change, so its check waits less later."""
        found = self._for(relative)
        if found is None or (self._warming is not None and not self._warming.done()):
            return
        server = self._server(*found)
        if server.dead or (server.ready and server.loop is asyncio.get_running_loop()):
            return

        async def start() -> None:
            async with self._guard():
                await server.ensure()

        self._warming = asyncio.ensure_future(start())

    def _guard(self) -> asyncio.Lock:
        # Made inside the loop that uses it; each asyncio.run has a loop of its own.
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    async def problems(self, before: Dict[str, Optional[bytes]]) -> Tuple[str, str]:
        """New errors that the servers report for this turn's files, and what to tell the model.

        ``before`` holds the content of each changed file at the start of the turn; None for a
        file that did not exist then. Errors that were there before are left out.
        """
        changed = [rel for rel in before if self._checkable(rel)][:MAX_CHECK_FILES]
        for spec, program in self._candidates():
            if spec.name in self._gave_up:
                continue
            files = [rel for rel in changed if Path(rel).suffix.lower() in spec.extensions]
            if not files:
                continue
            server = self._server(spec, program)
            async with self._guard():
                if not await server.ensure():
                    continue
                try:
                    found = await self._compare(server, files, before)
                except ServerFailure as exc:
                    server.fail(str(exc))
                    continue
            if found:
                return f"{spec.name} language server", found
        return "", ""

    def _checkable(self, relative: str) -> bool:
        path = self.root / relative
        return path.is_file() and path.stat().st_size <= MAX_FILE_BYTES and self.readable(relative)

    async def _compare(
        self, server: LspServer, files: List[str], before: Dict[str, Optional[bytes]]
    ) -> str:
        olds = {rel: before[rel] for rel in files if before.get(rel) is not None}
        related = await self._related(files, self.users)
        # Whatever else is open may have changed on the disk since the server saw it.
        others = {*related, *self._open(server)} - set(files)
        shown = {rel: old.decode("utf-8", "replace") for rel, old in olds.items()}
        shown.update({rel: _text_of(self.root, rel) for rel in others if self._checkable(rel)})
        await self._publish(server, shown)
        baseline = {
            uri: Counter(_key(item) for item in items if _is_error(item))
            for uri, items in server.diagnostics.items()
        }
        hoped = {server.uri(rel) for rel in related}
        await self._publish(server, {rel: _text_of(self.root, rel) for rel in files}, hoped)
        report = []
        for uri, items in sorted(server.diagnostics.items()):
            relative = relative_of(uri, str(self.root))
            if relative is None or not self.readable(relative):
                continue
            remaining = Counter(baseline.get(uri, Counter()))
            for item in sorted(
                items, key=lambda d: (d.get("range") or {}).get("start", {}).get("line", 0)
            ):
                if not _is_error(item):
                    continue
                if remaining[_key(item)]:
                    remaining[_key(item)] -= 1
                    continue
                if UNKNOWN_PACKAGE.search(str(item.get("message", ""))):
                    continue
                line = (item.get("range") or {}).get("start", {}).get("line", 0)
                report.append(f"{relative}:{line + 1}: {_plain(str(item.get('message', '')))}")
        if len(report) > MAX_REPORTED:
            report[MAX_REPORTED:] = [f"[{len(report) - MAX_REPORTED} more]"]
        return "\n".join(report)

    async def _related(self, files: List[str], find: Callable[[str], List[str]]) -> List[str]:
        """Files to open along, of the same language as those they were found for."""

        def look() -> List[str]:
            found: List[str] = []
            for one in files:
                for relative in find(one):
                    if relative not in found and relative not in files:
                        found.append(relative)
            return [relative for relative in found if self._checkable(relative)][:MAX_RELATED]

        return await asyncio.to_thread(look)

    def _open(self, server: LspServer) -> List[str]:
        names = (relative_of(uri, str(self.root)) for uri in server.docs)
        return [name for name in names if name and self._checkable(name)]

    async def _publish(
        self, server: LspServer, texts: Dict[str, str], hoped: Set[str] = frozenset()
    ) -> None:
        """Make the server show these texts, and wait for what it says about them."""
        since = server.counter
        sent = {server.uri(rel) for rel, text in texts.items() if server.sync(rel, text)}
        if server.pull:
            await server.ask_diagnostics(sent | hoped)
        elif sent and not await server.settle(sent, since, hoped):
            raise ServerFailure("it did not report the diagnostics in time")

    async def lookup(
        self, action: str, relative: str, symbol: str = "", line: Optional[int] = None
    ) -> str:
        """Answer one code_lookup request as plain lines for the model."""
        found = self._for(relative)
        if found is None:
            raise LookupFailure(f"no language server answers for {relative}")
        spec, program = found
        server = self._server(spec, program)
        async with self._guard():
            if not await server.ensure():
                raise LookupFailure(f"the {spec.name} language server is not available")
            try:
                return await self._answer(server, action, relative, symbol, line)
            except ServerFailure as exc:
                server.fail(str(exc))
                raise LookupFailure(f"the {spec.name} language server did not answer") from exc

    async def _answer(
        self, server: LspServer, action: str, relative: str, symbol: str, line: Optional[int]
    ) -> str:
        text = _text_of(self.root, relative)
        server.sync(relative, text)
        uri = server.uri(relative)
        if action == "symbols":
            result = await server.request(
                "textDocument/documentSymbol", {"textDocument": {"uri": uri}}
            )
            return "\n".join(_symbol_lines(result, symbol)) or "No symbols found."
        if not symbol:
            raise LookupFailure(f"{action} needs a symbol name")
        number, index = locate(text, symbol, line)
        line_text = split_lines(text)[number]
        position = {"line": number, "character": column(line_text, index, server.encoding)}
        params: Dict[str, Any] = {"textDocument": {"uri": uri}, "position": position}
        if action == "hover":
            return (
                _hover_text(await server.request("textDocument/hover", params))
                or "Nothing to show."
            )
        if action == "references":
            params["context"] = {"includeDeclaration": True}
            # Some servers answer from open files only until they have read the whole project.
            suffixes = self._for(relative)[0].extensions
            for other in {*self._open(server), *await self._related([symbol], self.naming)}:
                if other != relative and Path(other).suffix.lower() in suffixes:
                    server.sync(other, _text_of(self.root, other))
            result = await server.request("textDocument/references", params)
        else:
            result = await server.request("textDocument/definition", params)
        return self._render(_locations(result)) or f"No {action} found for {symbol}."

    def _render(self, locations: List[Tuple[str, int]]) -> str:
        """Each place as path:line and the line of code; only files of the project."""
        places: List[Tuple[str, int]] = []
        for uri, number in locations:
            relative = relative_of(uri, str(self.root))
            if relative is None or not self.readable(relative):
                continue
            if (relative, number) not in places:
                places.append((relative, number))
        cache: Dict[str, List[str]] = {}
        out = []
        for relative, number in places[:MAX_RESULTS]:
            if relative not in cache:
                cache[relative] = split_lines(_text_of(self.root, relative))
            code = cache[relative][number] if number < len(cache[relative]) else ""
            out.append(f"{relative}:{number + 1}: {_plain(code)}")
        if len(places) > MAX_RESULTS:
            out.append(f"[{len(places) - MAX_RESULTS} more; narrow the lookup]")
        return "\n".join(out)

    def close(self) -> None:
        """End every server, with what it started; called when the session ends."""
        warming, self._warming = self._warming, None
        if warming is not None and not warming.done() and not warming.get_loop().is_closed():
            warming.cancel()
        servers, self._servers = list(self._servers.values()), {}
        for server in servers:
            server.close()
