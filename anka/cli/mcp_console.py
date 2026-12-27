# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/mcp add, list, remove and restart NAME: MCP servers from a plain sentence or a pasted command.

Reading a command, an address, a JSON block or a "claude mcp add" line is done by rules; the model
is not asked. A value that looks like a key is never written into the settings file: the user names
the variable that holds it instead. The program starts with the user's rights, so the user says yes.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Sequence
from urllib.parse import urlparse

from rich.text import Text

from anka.agent.mcp import McpServer
from anka.agent.mcp_known import KNOWN, known_entry
from anka.agent.mcp_oauth import private_host
from anka.agent.packages import review_command
from anka.cli import settings as file_settings
from anka.cli.config.manager import McpServerConfig
from anka.cli.language import counted, t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable
from anka.screen.privacy import redact

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
URL = re.compile(r"https?://\S+")
KEY_NAME = re.compile(r"key|token|secret|password|passwd|credential", re.IGNORECASE)
KEY_SHAPE = re.compile(
    r"(?:sk|pk|ghp|gho|ghu|ghs|github_pat|xox[abprs]|glpat|AKIA|AIza)[-_][A-Za-z0-9_-]{8,}"
    r"|[A-Za-z0-9_-]{24,}"
)
KEY_QUERY = re.compile(r"[?&](?:api_?key|access_token|token|key|secret)=", re.IGNORECASE)
TRANSPORTS = {"stdio", "http", "sse", "streamable-http"}
JSON_KEYS = {"command", "args", "env", "url", "type", "transport", "headers"}
CLI_OPTIONS = {"--transport", "-t", "--url", "--env", "-e", "--header", "-H"}
ADD_USAGE = "/mcp add NAME, or the command, address or JSON of a server"
LAUNCHERS = {
    "npx",
    "uvx",
    "uv",
    "node",
    "python",
    "python3",
    "bun",
    "bunx",
    "deno",
    "docker",
    "pipx",
}
NO_KEYS = "Anka does not write keys into settings."
PLAIN_VALUES = {"", "0", "1", "true", "false", "on", "off", "yes", "no"}


@dataclass
class Draft:
    """A server as the user gave it, before the user says yes."""

    name: str = ""
    command: str = ""
    args: List[str] = field(default_factory=list)
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    env: Dict[str, str] = field(default_factory=dict)
    reads: List[str] = field(default_factory=list)
    # The user said yes to plain http on their own network for this one server.
    plain_home: bool = False

    def settings(self) -> Dict[str, Any]:
        """The block the settings file keeps: only what is not empty."""
        if self.url:
            data: Dict[str, Any] = {"url": self.url}
            if self.plain_home:
                data["plain_home"] = True
            if self.headers:
                data["headers"] = dict(self.headers)
            return data
        data = {"command": self.command}
        if self.args:
            data["args"] = list(self.args)
        if self.env:
            data["env"] = dict(self.env)
        if self.reads:
            data["approve"] = "read-only"
            data["reads"] = list(self.reads)
        return data


def looks_like_key(value: str) -> bool:
    """A value that is a key by its shape; a reference such as ${NAME} is not."""
    if not value or "${" in value:
        return False
    return bool(
        KEY_SHAPE.fullmatch(value) and re.search(r"\d", value) and re.search(r"[A-Za-z]", value)
    )


def server_in(text: str) -> str:
    """The one server that a sentence names: a JSON block, a command or an address; or nothing."""
    block = re.search(r"\{.*\bmcpServers\b.*\}", text, re.DOTALL)
    if block:
        return block[0]
    launchers = "|".join(sorted(LAUNCHERS, key=len, reverse=True))
    command = re.search(rf"(?:^|\s)((?:(?:claude|codex) mcp add|{launchers})\s+\S.*)$", text)
    if command:
        return command[1].strip().rstrip(".")
    urls = re.findall(r"https?://[^\s,;\"'<>]+", text)
    return urls[0].rstrip(".") if len(urls) == 1 else ""


def parse(text: str, root: Path) -> Draft:
    """The server a sentence or a pasted command means; a text that means none is refused."""
    given = re.search(r"(?:^|\s)--as\s+(\S+)", text)
    body = (text[: given.start()] + text[given.end() :]).strip() if given else text.strip()
    body = _unfenced(body)
    if not body:
        raise RuntimeError(t("Usage: {usage}", usage=ADD_USAGE))
    if body.startswith("{"):
        draft = _from_json(body)
    else:
        words = _words(body)
        entry = known_entry(words[0]) if words else None
        if entry is not None:
            draft = _from_known(entry, words[1:])
        elif words[:3] in (["claude", "mcp", "add"], ["codex", "mcp", "add"]):
            draft = _from_cli(words[3:])
        elif len(words) > 2 and words[1] in LAUNCHERS and NAME.fullmatch(words[0]):
            draft = _from_command(words[1:])  # "echo npx ...", as other tools write it.
            draft.name = words[0]
        elif URL.fullmatch(body):
            draft = Draft(url=body, name=_url_name(body))
        elif server_in(body) and server_in(body) != body:  # "connect this: npx ..."
            return parse(server_in(text), root)
        else:
            draft = _from_command(words)
    draft.name = given.group(1) if given else draft.name
    if not NAME.fullmatch(draft.name):
        raise RuntimeError(t("A name is lowercase letters, digits and dashes: use --as NAME."))
    _check_keys(draft)
    return draft


def _unfenced(body: str) -> str:
    """A code fence around a pasted block is cut off; nothing else is."""
    if body.startswith("```"):
        body = body.strip("`").strip()
        body = body[4:].strip() if body.lower().startswith("json") else body
    return body


def _words(body: str) -> List[str]:
    try:
        if os.name == "nt":  # There a backslash belongs to the path.
            words = shlex.split(body, posix=False)
            return [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "\"'" else w for w in words]
        return shlex.split(body)
    except ValueError as exc:
        raise RuntimeError(t("The command has a quote that is not closed.")) from exc


def _from_known(entry: Any, rest: Sequence[str]) -> Draft:
    if entry.takes_address:
        return _from_known_address(entry, rest)
    if not entry.takes_paths:
        if rest:
            raise RuntimeError(t("{name} takes no words after its name.", name=entry.name))
        return Draft(
            name=entry.name,
            command=entry.command,
            args=list(entry.args),
            url=entry.url,
            headers=dict(entry.headers),
            env=dict(entry.env),
            reads=list(entry.reads),
        )
    folders = [os.path.abspath(os.path.expanduser(word)) for word in rest]
    if not folders:
        raise RuntimeError(
            t(
                "Name a folder after {name}, such as {example}.",
                name=entry.name,
                example=f"/mcp add {entry.name} ~/docs",
            )
        )
    for folder in folders:
        if not os.path.isdir(folder):
            raise RuntimeError(t("{path} is not a folder.", path=printable(folder)))
    return Draft(name=entry.name, command=entry.command, args=[*entry.args, *folders])


def _from_known_address(entry: Any, rest: Sequence[str]) -> Draft:
    """A server on the user's own address: one http or https address, then the maker's path."""
    if len(rest) != 1 or not re.fullmatch(r"https?://\S+", rest[0]):
        raise RuntimeError(
            t(
                "Give the address of your {name}, such as {example}.",
                name=entry.name,
                example=f"/mcp add {entry.name} http://homeassistant.local:8123",
            )
        )
    address = rest[0].rstrip("/")
    if not address.endswith(entry.path):
        address += entry.path
    if address.startswith("http://"):
        if not private_host(address):
            raise RuntimeError(
                t(
                    "Plain http is only for an address on your own network, such as {example}.",
                    example="http://homeassistant.local:8123",
                )
            )
        return Draft(name=entry.name, url=address, plain_home=True)
    return Draft(name=entry.name, url=address)


def _from_json(body: str) -> Draft:
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise RuntimeError(t("This JSON cannot be read.")) from exc
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict) or len(servers) != 1:
        raise RuntimeError(t("Give one server at a time, as {shape}.", shape="mcpServers"))
    name, spec = next(iter(servers.items()))
    if not isinstance(spec, dict):
        raise RuntimeError(t("This JSON cannot be read."))
    for key in spec:
        if key not in JSON_KEYS:
            raise RuntimeError(t("Anka does not know {key} in this server.", key=printable(key)))
    if spec.get("type", spec.get("transport", "stdio")) not in TRANSPORTS:
        raise RuntimeError(t("Anka does not know this transport."))
    draft = Draft(name=str(name))
    if spec.get("url"):
        if spec.get("command"):
            raise RuntimeError(t("A server has either a command or an address, not both."))
        draft.url = _text_value(spec["url"])
        draft.headers = _text_map(spec.get("headers"))
    elif spec.get("command"):
        draft.command = _text_value(spec["command"])
        draft.args = [_text_value(item) for item in _list(spec.get("args"))]
        draft.env = _text_map(spec.get("env"))
    else:
        raise RuntimeError(t("This server has no command and no address."))
    return draft


def _from_cli(rest: Sequence[str]) -> Draft:
    """The words after "claude mcp add" or "codex mcp add": options, a name, then the program or address."""
    draft = Draft()
    positional: List[str] = []
    words = list(rest)
    while words:
        word = words.pop(0)
        if word == "--":
            positional.extend(words)
            break
        if word in CLI_OPTIONS:
            if not words:
                raise RuntimeError(t("The option {option} needs a value.", option=word))
            value = words.pop(0)
            if word in ("--transport", "-t"):
                if value not in TRANSPORTS:
                    raise RuntimeError(t("Anka does not know this transport."))
            elif word == "--url":
                draft.url = value
            elif word in ("--env", "-e"):
                name, _, text = value.partition("=")
                draft.env[name] = text
            else:
                name, _, text = value.partition(":")
                draft.headers[name.strip()] = text.strip()
            continue
        if word.startswith("-"):
            raise RuntimeError(
                t("Anka does not know the option {option} in this line.", option=word)
            )
        positional.append(word)
    if not positional:
        raise RuntimeError(t("Give the server a name after add."))
    draft.name = positional.pop(0)
    if draft.url and positional:
        raise RuntimeError(t("A server has either a command or an address, not both."))
    if not draft.url and positional and URL.fullmatch(positional[0]):
        draft.url = positional.pop(0)
    if draft.url:
        return draft
    if not positional:
        raise RuntimeError(t("This server has no command and no address."))
    draft.command, draft.args = positional[0], positional[1:]
    return draft


def _from_command(words: Sequence[str]) -> Draft:
    """A pasted command: the program must be on this computer, or be a path to one."""
    if not words:
        raise RuntimeError(t("Usage: {usage}", usage=ADD_USAGE))
    program = words[0]
    # A word such as "make" is on many computers too: only launchers and paths are programs.
    launched = (
        program in LAUNCHERS or "/" in program or "\\" in program or program.startswith(("~", "."))
    )
    if not launched or not (shutil.which(program) or os.path.isfile(os.path.expanduser(program))):
        raise RuntimeError(
            t(
                "Anka did not understand it. Paste the command, the address or the JSON of the server, or a name from /mcp list."
            )
        )
    named = re.search(r"(?:mcp-server-|server-|mcp-)([a-z0-9]+(?:-[a-z0-9]+)*)", " ".join(words))
    name = named.group(1) if named else _slug(program)
    return Draft(name=name, command=program, args=list(words[1:]))


def _url_name(url: str) -> str:
    host = (urlparse(url).hostname or "").split(".")
    labels = [label for label in host if label not in ("mcp", "www", "api")]
    return _slug(labels[0] if labels else host[0])


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")[:32]


def _list(value: Any) -> List[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise RuntimeError(t("This JSON cannot be read."))
    return value


def _text_value(value: Any) -> str:
    if not isinstance(value, str):
        raise RuntimeError(t("This JSON cannot be read."))
    return value


def _text_map(value: Any) -> Dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RuntimeError(t("This JSON cannot be read."))
    return {str(name): _text_value(item) for name, item in value.items()}


def _holds_key(word: str) -> bool:
    """An argument such as --token=abc, a password in an address, or a key by its shape."""
    name, equals, value = word.partition("=")
    if equals and KEY_NAME.search(name) and value.lower() not in PLAIN_VALUES and "${" not in value:
        return True
    if re.search(r"://[^/@\s:]*:(?!\$\{)[^/@\s]+@", word):
        return True
    return looks_like_key(word) or looks_like_key(value) or redact(word) != word


def _check_keys(draft: Draft) -> None:
    """No key is written into the settings; a variable's name is written instead."""
    if (
        KEY_QUERY.search(draft.url)
        or urlparse(draft.url).password
        or redact(draft.url) != draft.url
    ):
        raise RuntimeError(t("The address holds a key. {no}", no=t(NO_KEYS)))
    for name, value in draft.env.items():
        named = KEY_NAME.search(name) and value.lower() not in PLAIN_VALUES
        if value and "${" not in value and (named or looks_like_key(value)):
            raise RuntimeError(
                t(
                    "The value of {name} looks like a key. {no} Put the key in your shell, and write ${{{name}}} as its value.",
                    name=printable(name),
                    no=t(NO_KEYS),
                )
            )
        if looks_like_key(value):
            raise RuntimeError(t("A value looks like a key. {no}", no=t(NO_KEYS)))
    for name, value in draft.headers.items():
        if (
            value
            and "${" not in value
            and (KEY_NAME.search(name) or name.lower() == "authorization" or looks_like_key(value))
        ):
            raise RuntimeError(t("A header holds a key. {no}", no=t(NO_KEYS)))
    after_key_option = any(
        first.startswith("-") and KEY_NAME.search(first) and "=" not in first and "${" not in second
        for first, second in zip(draft.args, draft.args[1:])
    )
    if after_key_option or any(_holds_key(word) for word in [draft.command, *draft.args]):
        raise RuntimeError(t("An argument looks like a key. {no}", no=t(NO_KEYS)))


async def command(shell: Any, argument: str) -> bool:
    """Run /mcp add, list, remove or restart NAME; False for the forms that stay as they were."""
    verb, _, rest = argument.partition(" ")
    rest = rest.strip()
    if verb == "add" and rest.startswith("again "):
        await _again(shell, rest[len("again ") :].strip())
    elif verb == "add" and rest:
        await _add(shell, rest)
    elif verb == "add":
        raise RuntimeError(t("Usage: {usage}", usage=ADD_USAGE))
    elif verb == "list" and not rest:
        _known_list(shell)
    elif verb == "remove" and rest:
        await _remove(shell, rest)
    elif verb == "restart" and rest:
        await _restart(shell, rest)
    elif verb in ("list", "remove") or (verb == "restart" and rest):
        raise RuntimeError(t("Usage: {usage}", usage="/mcp [add|list|remove|restart NAME]"))
    else:
        return False
    return True


async def _again(shell: Any, name: str) -> None:
    """Connect a server of the user's own network again, after the plain http rule: one question."""
    server = shell.cfg.mcp_servers.get(name)
    if server is None:
        raise RuntimeError(t("No server named {name}.", name=printable(name)))
    if not server.url.startswith("http://") or not private_host(server.url):
        raise RuntimeError(
            t(
                "{name} is not plain http on your own network, so there is nothing to answer.",
                name=name,
            )
        )
    draft = Draft(name=name, url=server.url, headers=dict(server.headers), plain_home=True)
    await _ask_and_write(shell, draft, replace=True)


async def _add(shell: Any, text: str, name: str = "") -> None:
    draft = parse(text, shell.root_path)
    if name:  # Named by the caller, such as a skill; a name inside the text does not count.
        draft.name = name
    if draft.name in shell.cfg.mcp_servers:
        raise RuntimeError(
            t("There is a server named {name} already. /mcp remove {name} first.", name=draft.name)
        )
    await _ask_and_write(shell, draft, replace=False)


async def _ask_and_write(shell: Any, draft: Draft, replace: bool) -> None:
    path = shell.config_mgr.global_config_path
    text = None
    if replace:  # The old block goes first, so that the file keeps one block for the name.
        _, text = file_settings.plan_server(path, draft.name, None)
    before, after = file_settings.plan_server(path, draft.name, draft.settings(), text=text)
    shown = _shown(draft, shell.root_path)
    if not await _yes(shell, t("Add the server {name}?", name=draft.name), shown):
        shell.console.print(Text(t("Nothing was added."), LOOK.muted))
        return
    file_settings.write_text(path, after)
    shell._reload_settings("mcp_servers")
    if replace and shell.mcp.server(draft.name) is not None:
        await shell.mcp.drop(draft.name)
    server = await shell.mcp.add(draft.name, McpServerConfig(**draft.settings()))
    shell.console.print(
        Text(t("Added {name}. It is kept in {file}.", name=draft.name, file=str(path)), LOOK.good)
    )
    _show(shell, [server])


def _shown(draft: Draft, root: Path) -> List[str]:
    """What the user reads before saying yes, with values of settings only as names."""
    lines: List[str] = []
    if draft.url:
        lines.append(t("Address: {url}", url=printable(draft.url)))
        if draft.plain_home:  # The one question says so: nothing on this address is encrypted.
            lines.append(t("Plain http: the traffic is not encrypted; only on your own network."))
    else:
        command = " ".join([draft.command, *draft.args])
        lines.append(t("Program: {command}", command=printable(command)))
        lines.append(t("It starts this program with your rights."))
        review = review_command(
            " ".join(shlex.quote(word) for word in [draft.command, *draft.args]), root
        )
        if review is not None:
            lines += [printable(line) for line in review.lines()]
    if draft.env:
        names = ", ".join(sorted(printable(name) for name in draft.env))
        lines.append(t("Environment values: {names}", names=names))
    if draft.reads:
        lines.append(
            t(
                "These tools only read and run without a question: {names}",
                names=", ".join(draft.reads),
            )
        )
    if draft.headers:
        names = ", ".join(sorted(printable(name) for name in draft.headers))
        lines.append(t("Header names: {names}", names=names))
    return lines


async def _yes(shell: Any, question: str, lines: Sequence[str]) -> bool:
    for line in lines:
        shell.console.print(Text(line, LOOK.muted))
    choice = await shell.screen.choose_async(
        printable(question),
        [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
        "",
    )
    return choice == "yes"


async def _remove(shell: Any, name: str) -> None:
    if name not in shell.cfg.mcp_servers:
        raise RuntimeError(_no_server(shell, name))
    path = shell.config_mgr.global_config_path
    _before, after = file_settings.plan_server(path, name, None)
    if not await _yes(
        shell, t("Remove the server {name} from your settings? Its tools stop.", name=name), []
    ):
        shell.console.print(Text(t("Nothing was removed."), LOOK.muted))
        return
    file_settings.write_text(path, after)
    shell._reload_settings("mcp_servers")
    await shell.mcp.drop(name)
    shell.console.print(Text(t("Removed {name}.", name=name), LOOK.good))


async def _restart(shell: Any, name: str) -> None:
    if shell.mcp.server(name) is None:
        raise RuntimeError(_no_server(shell, name))
    shell.view.begin()
    shell.view.working("Starting MCP servers")
    with shell._busy(shell.view.render, shell.view.status):
        server = await shell.mcp.restart(name)
    _show(shell, [server])


def _no_server(shell: Any, name: str) -> str:
    names = ", ".join(sorted(shell.cfg.mcp_servers)) or t("none")
    return t("No server named {name}. Servers: {names}", name=printable(name), names=names)


def _known_list(shell: Any) -> None:
    """The built-in list: names and addresses that are known, made by others."""
    shell.console.print(Text(t("Servers made by others. Add one with /mcp add NAME."), LOOK.muted))
    for entry in KNOWN:
        line = Text.assemble((entry.name, "bold"), "  ", t(entry.line), "  ")
        line.append(t("Needs: {needs}", needs=t(entry.needs)), LOOK.muted)
        line.append(f"  {entry.maker}", LOOK.muted)
        shell.console.print(line, no_wrap=True, overflow="ellipsis")


def _show(shell: Any, servers: Sequence[McpServer]) -> None:
    for server in servers:
        good = server.running
        if good:
            status = counted(len(server.tools), "{count} tool", "{count} tools")
        else:
            status = printable(server.error_shown or server.error or t("ended"))
        shell.console.print(
            Text.assemble(
                ("✓ " if good else "✗ ", LOOK.good if good else LOOK.bad),
                (server.name, "bold"),
                f"  {status}",
            )
        )
        for tool in server.tools if good else []:
            line = Text(f"    {printable(tool.name)}  ")
            line.append(printable(" ".join(tool.description.split())), LOOK.muted)
            shell.console.print(line, no_wrap=True, overflow="ellipsis")


def answerer(shell: Any):
    """What a server's question does in the console: the user answers each field, or says no."""

    # The fields of two servers would mix in one box. Made in the running loop: Python 3.9 ties a
    # lock to the loop that is there when it is made, and at the start there is none.
    locks: Dict[Any, asyncio.Lock] = {}

    async def answer(server: str, text: str, fields: Sequence[Dict[str, Any]]) -> Any:
        loop = asyncio.get_running_loop()
        if loop not in locks:
            locks.clear()
            locks[loop] = asyncio.Lock()
        async with locks[loop]:
            return await asked(server, text, fields)

    async def asked(server: str, text: str, fields: Sequence[Dict[str, Any]]) -> Any:
        shell.console.print(
            Text(printable(t("{server} asks you something.", server=server)), LOOK.warn)
        )
        if text:
            shell.console.print(Text(printable(text)[:500], LOOK.muted))
        if not fields:
            return "decline"
        choice = await shell.screen.choose_async(
            printable(t("Answer {server}?", server=server)),
            [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
            "",
        )
        if choice is None:
            return "cancel"
        if choice != "yes":
            return "decline"
        content: Dict[str, Any] = {}
        for item in fields:
            value = await _field(shell, server, item)
            if value is None:
                return "cancel"
            if value != "":
                content[item["name"]] = value
        return content

    return answer


async def _field(shell: Any, server: str, item: Dict[str, Any]) -> Any:
    """One answer: a choice, a yes or no, or typed text. None when the user cancels."""
    title = printable(
        f"{server}: {item['name']}" + (f" ({item['description']})" if item["description"] else "")
    )
    if item["kind"] == "enum":
        options = [Option(value, value) for value in item["choices"]]
        return await shell.screen.choose_async(title, options, "")
    if item["kind"] == "boolean":
        choice = await shell.screen.choose_async(
            title, [Option("yes", t("Yes"), key="y"), Option("no", t("No"), key="n")], ""
        )
        return None if choice is None else choice == "yes"
    while True:
        typed = (await shell.screen.ask_reason(title)).strip()
        if not typed:
            return None if item["required"] else ""
        if item["kind"] == "string":
            return typed
        number = _number(typed, float if item["kind"] == "number" else int)
        if number is not None:
            return number
        shell.console.print(Text(t("This is no number: {text}", text=printable(typed)), LOOK.warn))


def _number(text: str, kind: Any) -> Any:
    try:
        return kind(text)
    except ValueError:
        return None
