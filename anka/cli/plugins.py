# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Installing plugins from Git or a folder: reading them safely, showing them, and storing them.

Nothing here runs a file of a plugin. Git only copies objects: no checkout, no hooks, no
submodules, no filters, no credential prompts, and only https, ssh, or a folder the user names.
Every step that changes the store is preceded by a Proposal the user can read.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import yaml

from anka.agent import known_bad, plugin_views, project_servers
from anka.agent.plugins import KINDS, MANIFESTS, MARKER, NAME, Plugin, installed, plugins_root
from anka.cli.language import t
from anka.cli.ui.style import printable
from anka.workspace import stays_inside

MAX_FILES = 300
MAX_FILE_BYTES = 200_000
MAX_BYTES = 2_000_000
MAX_TREE = 20_000
GIT_TIMEOUT = 300
RESERVED = frozenset({"mcp"})
WINDOWS_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{n}" for n in range(1, 10)),
        *(f"lpt{n}" for n in range(1, 10)),
    }
)
OWNER_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
SCP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9_.-]*:[^-\s][^\s]*")
# Claude Code parts that Anka does not take over; listed so the user knows they were left out.
LEFT_OUT = {
    "hooks": "hooks",
    "hooks.json": "hooks",
    "mcp.json": "MCP servers",
    "settings.json": "settings",
    "settings.local.json": "settings",
    ".claude": "settings and permissions",
    ".lsp.json": "language servers",
    "linters": "linters",
}
# (mode, kind, sha or absolute path, size, path)
Row = Tuple[str, str, str, int, str]


class PluginError(RuntimeError):
    pass


@dataclass(frozen=True)
class Proposal:
    """What installing or updating would do, shown before anything is written."""

    plugin: Plugin
    files: Dict[str, bytes]
    previous: Optional[Plugin]
    changes: Tuple[str, ...]
    # The servers and hooks the plugin's .mcp.json asks for; they stay off until allow().
    parts: Optional[project_servers.Proposal] = None


def _parts(plugin: Plugin, files: Dict[str, bytes]) -> Optional[project_servers.Proposal]:
    data = files.get(project_servers.FILE)
    if data is None:
        return None
    return project_servers.parse(plugins_root() / plugin.name, data)


def prepare_add(source: str, ref: str = "") -> Proposal:
    address, local, fallback = _address(source)
    if ref and local and not (Path(address) / ".git").exists():
        raise PluginError(t("--ref needs a Git repository; a plain folder has no branches or tags"))
    if ref.startswith("-"):
        raise PluginError(t("The ref {ref} is not allowed", ref=ref))
    # A folder is stored as its full path, so a later update finds the same one.
    plugin, files = _fetch(address if local else source.strip(), address, local, fallback, ref)
    _refuse_known_bad(plugin, files)
    if plugin.folder.exists():
        raise PluginError(
            t(
                "The plugin {name} is already installed; remove it first or update it",
                name=plugin.name,
            )
        )
    return Proposal(
        plugin,
        files,
        None,
        tuple(f"added {path}" for path in sorted(files)),
        _parts(plugin, files),
    )


def prepare_update(name: str) -> Proposal:
    current = _named(name)
    address, local, fallback = _address(current.source)
    plugin, files = _fetch(current.source, address, local, fallback, current.ref)
    if plugin.name != current.name:
        raise PluginError(
            t("The plugin now calls itself {name}; remove it and add it again", name=plugin.name)
        )
    _refuse_known_bad(plugin, files)
    old = _read_folder(current.folder)
    return Proposal(plugin, files, current, _diff(old, files), _parts(plugin, files))


def preview_allow(name: str) -> project_servers.Proposal:
    """The servers and hooks of an installed plugin, as its files are now; nothing is turned on."""
    current = _named(name)
    parts = project_servers.read(current.folder)
    if parts is None or not (parts.servers or parts.hooks):
        raise PluginError(t("The plugin {name} has no servers or hooks to turn on", name=name))
    return parts


def allow(name: str) -> project_servers.Proposal:
    """Turn on the servers and hooks of an installed plugin, as its files are now."""
    parts = preview_allow(name)
    project_servers.approve(_named(name).folder, parts.digest)
    return parts


def parts_lines(parts: project_servers.Proposal) -> List[str]:
    """What a plugin's servers and hooks are, one line each, with the problems of the file."""
    return [*parts.lines, *(f"! {problem}" for problem in parts.problems)]


def _refuse_known_bad(plugin: Plugin, files: Dict[str, bytes]) -> None:
    """Nothing on the list of known bad add-ons is installed, not even by an update."""
    reasons = known_bad.found(plugin.name, plugin.source, files)
    if reasons:
        raise PluginError(
            t(
                "Not installed: {name} is on the list of known bad add-ons ({why}). "
                "Remove it from {file} to allow it",
                name=plugin.name,
                why=", ".join(reasons),
                file=known_bad.FILE_NAME,
            )
        )


def apply(proposal: Proposal) -> Plugin:
    """Write the files and the record of a proposal, replacing an older install of the same name."""
    _refuse_known_bad(proposal.plugin, proposal.files)
    root = plugins_root()
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=str(root)))
    try:
        for relative, data in proposal.files.items():
            target = staging / relative
            if not stays_inside(staging, target):
                raise PluginError(t("The path {path} leaves the plugin", path=relative))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (staging / MARKER).write_text(
            json.dumps(_record(proposal.plugin), indent=2), encoding="utf-8"
        )
        final = proposal.plugin.folder
        # The old one goes only once the new one is in place.
        old = staging.with_name(staging.name + "-old")
        if final.exists():
            os.replace(final, old)
        try:
            os.replace(staging, final)
        except OSError:
            if old.exists():
                os.replace(old, final)
            raise
        shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return proposal.plugin


def remove(name: str) -> Plugin:
    current = _named(name)
    shutil.rmtree(current.folder)
    return current


def describe(proposal: Proposal) -> List[str]:
    """The lines that show what a proposal brings, before the user answers."""
    plugin = proposal.plugin
    title = plugin.name + (f" {plugin.version}" if plugin.version else "")
    lines = [t("Plugin: {title}", title=title), t("Source: {source}", source=plugin.source)]
    near = known_bad.look_alike(plugin.name)
    if near:
        lines.append(
            t(
                "! The name looks like {near}, a well-known package. Check the source before you install it",
                near=near,
            )
        )
    lines.append(t("Commit: {commit}", commit=plugin.commit))
    if plugin.ref:
        lines.append(t("Ref: {ref}", ref=plugin.ref))
    if plugin.description:
        lines.append(plugin.description)
    lines.append(t("Commands: {items}", items=_listed(f"/{plugin.name}:", plugin.commands)))
    lines.append(t("Skills: {items}", items=_listed(f"{plugin.name}:", plugin.skills)))
    lines.append(t("Agents: {items}", items=_listed(f"{plugin.name}:", plugin.agents)))
    if plugin.shows:
        lines.append(t("Pages, panels, commands: {items}", items=_listed("", plugin.shows)))
    lines.append(t("Left out, not taken over: {items}", items=_listed("", plugin.left_out)))
    parts = proposal.parts
    if parts is not None and (parts.lines or parts.problems):
        lines.append(t("Servers and hooks, off until you allow them with allow:"))
        lines.extend(f"  {line}" for line in parts_lines(parts))
    if proposal.previous is not None:
        lines.append(t("Changed since {commit}:", commit=proposal.previous.commit[:12]))
        lines.extend(f"  {change}" for change in proposal.changes)
        if not proposal.changes:
            lines.append(t("  nothing changes"))
    return lines


def _listed(prefix: str, items: Tuple[str, ...]) -> str:
    return ", ".join(prefix + item for item in items) if items else t("none")


def _named(name: str) -> Plugin:
    for plugin in installed():
        if plugin.name == name:
            return plugin
    raise PluginError(t("No plugin named {name} is installed", name=name))


def _record(plugin: Plugin) -> Dict[str, Any]:
    return {
        "name": plugin.name,
        "source": plugin.source,
        "commit": plugin.commit,
        "ref": plugin.ref,
        "version": plugin.version,
        "description": plugin.description,
        "commands": list(plugin.commands),
        "skills": list(plugin.skills),
        "agents": list(plugin.agents),
        "left_out": list(plugin.left_out),
        "shows": list(plugin.shows),
    }


def _address(source: str) -> Tuple[str, bool, str]:
    """The Git address or folder that a source means, whether it is local, and a default name."""
    text = source.strip()
    if not text or text.startswith("-") or any(ord(char) < 33 for char in text):
        raise PluginError(t("Give owner/repo, an https or ssh Git address, or a folder"))
    folder = Path(text).expanduser()
    if folder.is_dir():
        resolved = folder.resolve()
        return str(resolved), True, resolved.name
    if OWNER_REPO.fullmatch(text):
        return f"https://github.com/{text}.git", False, text.split("/")[-1].removesuffix(".git")
    parts = urlsplit(text)
    if parts.username is not None or parts.password is not None:
        raise PluginError(t("Put no user name or password in the address"))
    if parts.scheme in ("https", "ssh") and parts.hostname and not parts.hostname.startswith("-"):
        return text, False, _last(text)
    if SCP.fullmatch(text):
        return text, False, _last(text)
    raise PluginError(
        t(
            "Only owner/repo, https or ssh Git addresses, and folders on this computer, can be installed"
        )
    )


def _last(address: str) -> str:
    return address.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1].removesuffix(".git")


def _fetch(
    source: str, address: str, local: bool, fallback: str, ref: str
) -> Tuple[Plugin, Dict[str, bytes]]:
    if local and not (Path(address) / ".git").exists():
        rows, read = _folder_rows(Path(address))
        return _assemble(source, fallback, None, ref, rows, read)
    if shutil.which("git") is None:
        raise PluginError(t("Git is needed to install plugins from Git"))
    scratch = Path(tempfile.mkdtemp(prefix="anka-plugin-"))
    try:
        bare = scratch / "repo.git"
        transports = ("file",) if local else (("ssh",) if _is_ssh(address) else ("https",))
        extra = ["--no-local"] if local else []
        _git(
            [
                "clone",
                "--mirror",
                "--no-checkout",
                "--no-recurse-submodules",
                "--template=",
                *extra,
                "--",
                address,
                str(bare),
            ],  # fmt: skip
            transports=transports,
        )
        commit = _commit(bare, ref, source)
        rows = _tree_rows(bare, commit)

        def read(selected: List[Row]) -> Dict[str, bytes]:
            wanted = _read_blobs(bare, [row[2] for row in selected])
            return {row[4]: wanted[row[2]] for row in selected}

        return _assemble(source, fallback, commit, ref, rows, read)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _is_ssh(address: str) -> bool:
    return address.startswith("ssh://") or SCP.fullmatch(address) is not None


def _git(args: List[str], transports: Tuple[str, ...] = (), stdin: bytes = b"") -> bytes:
    config = ["-c", "protocol.allow=never", "-c", "fetch.fsckObjects=true"]
    config += ["-c", "transfer.fsckObjects=true"]
    for transport in transports:
        config += ["-c", f"protocol.{transport}.allow=always"]
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_INDEX_FILE")
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
    try:
        done = subprocess.run(
            ["git", *config, *args],
            input=stdin,
            capture_output=True,
            env=env,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PluginError(t("Git took too long; nothing was installed")) from exc
    if done.returncode:
        error = done.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise PluginError(t("Git failed: {error}", error=error))
    return done.stdout


def _commit(bare: Path, ref: str, source: str) -> str:
    spec = ref or "HEAD"
    try:
        out = _git(["--git-dir", str(bare), "rev-parse", "--verify", "--quiet",
                    "--end-of-options", f"{spec}^{{commit}}"])  # fmt: skip
    except PluginError as exc:
        raise PluginError(
            t("No branch, tag, or commit {ref} in {source}", ref=spec, source=source)
        ) from exc
    return out.decode("ascii").strip()


def _tree_rows(bare: Path, commit: str) -> List[Row]:
    out = _git(["--git-dir", str(bare), "ls-tree", "-r", "-l", "-z", "--full-tree", commit])
    rows: List[Row] = []
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, raw = record.partition(b"\t")
        mode, kind, sha, size = meta.decode("ascii").split()
        path = raw.decode("utf-8", errors="strict")
        rows.append((mode, kind, sha, int(size) if size.isdigit() else 0, path))
        if len(rows) > MAX_TREE:
            raise PluginError(t("The repository has too many files to be a plugin"))
    return rows


def _read_blobs(bare: Path, shas: List[str]) -> Dict[str, bytes]:
    if not shas:
        return {}
    out = _git(
        ["--git-dir", str(bare), "cat-file", "--batch"], stdin=("\n".join(shas) + "\n").encode()
    )
    data: Dict[str, bytes] = {}
    position = 0
    while position < len(out):
        end = out.index(b"\n", position)
        header = out[position:end].split()
        if len(header) != 3:
            raise PluginError(t("Git did not return a file of the plugin"))
        size = int(header[2])
        data[header[0].decode("ascii")] = out[end + 1 : end + 1 + size]
        position = end + 2 + size
    return data


def _folder_rows(folder: Path) -> Tuple[List[Row], Callable[[List[Row]], Dict[str, bytes]]]:
    rows: List[Row] = []
    for current, dirnames, filenames in os.walk(folder):
        for name in dirnames + filenames:
            item = Path(current) / name
            if item.is_symlink():
                raise PluginError(
                    t("{path} is a link; plugins with links cannot be installed", path=item.name)
                )
            if item.is_file():
                relative = item.relative_to(folder).as_posix()
                rows.append(("100644", "blob", str(item), item.stat().st_size, relative))
        if len(rows) > MAX_TREE:
            raise PluginError(t("The folder has too many files to be a plugin"))

    def read(selected: List[Row]) -> Dict[str, bytes]:
        return {row[4]: Path(row[2]).read_bytes() for row in selected}

    return rows, read


def _folder_commit(files: Dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.encode("utf-8") + b"\0" + files[path] + b"\0")
    return "sha256:" + digest.hexdigest()


def _assemble(
    source: str,
    fallback: str,
    commit: Optional[str],
    ref: str,
    rows: List[Row],
    read: Callable[[List[Row]], Dict[str, bytes]],
) -> Tuple[Plugin, Dict[str, bytes]]:
    for row in rows:
        _safe_path(row[4])
        if row[0] == "120000":
            raise PluginError(
                t("{path} is a link; plugins with links cannot be installed", path=row[4])
            )
    chosen = [row for row in rows if row[1] == "blob" and _wanted(row[4])]
    if len(chosen) > MAX_FILES or sum(row[3] for row in chosen) > MAX_BYTES:
        raise PluginError(t("The plugin is too large"))
    if any(row[3] > MAX_FILE_BYTES for row in chosen):
        raise PluginError(t("A file of the plugin is too large"))
    files = read(chosen)
    # A plain folder has no commit, so its content is what gets pinned.
    pinned = commit or _folder_commit(files)
    left_out = _left_out(rows)
    fields = _manifest(files)
    name = str(fields.get("name") or fallback).strip()
    if not NAME.fullmatch(name) or name in RESERVED:
        raise PluginError(
            t(
                "The plugin name {name} is not allowed; use lowercase letters, digits and dashes",
                name=name,
            )
        )
    commands = _names(files, r"commands/([^/]+)\.md")
    agents = _names(files, r"agents/([^/]+)\.md")
    skills = _names(files, r"skills/([^/]+)/SKILL\.md")
    views = plugin_views.parse(name, files.get(plugin_views.VIEWS_FILE, b""))
    if not (commands or skills or agents or views.shows()):
        raise PluginError(
            t("The plugin has no commands, skills, agents, pages, panels, or commands")
        )
    plugin = Plugin(
        name=name,
        source=source,
        commit=pinned,
        ref=ref,
        version=printable(str(fields.get("version") or "")[:40]),
        description=printable(" ".join(str(fields.get("description") or "").split())[:300]),
        commands=commands,
        skills=skills,
        agents=agents,
        left_out=left_out + tuple(views.problems),
        shows=views.shows(),
    )
    return plugin, files


def _wanted(path: str) -> bool:
    parts = path.split("/")
    if path in MANIFESTS or path == project_servers.FILE or path == plugin_views.VIEWS_FILE:
        return True
    if parts[0] == "pages":
        return len(parts) == 2 and parts[1].endswith(".html")
    if parts[0] in ("commands", "agents"):
        return len(parts) == 2 and parts[1].endswith(".md")
    return parts[0] == "skills" and len(parts) >= 3


def _safe_path(path: str) -> None:
    """Refuse names that escape the folder or that Windows cannot store."""
    if not path or "\\" in path or ":" in path or path.startswith("/") or len(path) > 1000:
        raise PluginError(t("The path {path} is not allowed", path=path))
    if not path.isprintable():
        raise PluginError(t("The path {path} is not allowed", path=path))
    for part in PurePosixPath(path).parts:
        if part in ("", ".", "..") or part != part.rstrip(" ."):
            raise PluginError(t("The path {path} is not allowed", path=path))
        if part.split(".")[0].rstrip(" ").lower() in WINDOWS_NAMES or len(part) > 200:
            raise PluginError(t("The path {path} is not allowed", path=path))


def _left_out(rows: List[Row]) -> Tuple[str, ...]:
    items = set()
    for _mode, kind, _sha, _size, path in rows:
        top = path.split("/")[0]
        if top in LEFT_OUT:
            items.add(f"{top}: {t(LEFT_OUT[top])}")
        elif kind == "commit":
            items.add(f"{path}: {t('submodule, not fetched')}")
        elif top in KINDS and kind == "blob" and not _wanted(path):
            items.add(f"{path}: {t('not read')}")
    return tuple(sorted(items))


def _names(files: Dict[str, bytes], pattern: str) -> Tuple[str, ...]:
    found = []
    for path in files:
        match = re.fullmatch(pattern, path)
        if match and NAME.fullmatch(match.group(1)):
            found.append(match.group(1))
    return tuple(sorted(found))


def _manifest(files: Dict[str, bytes]) -> Dict[str, Any]:
    for path in MANIFESTS:
        if path not in files:
            continue
        try:
            text = files[path].decode("utf-8")
            fields = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
        except (UnicodeDecodeError, ValueError, yaml.YAMLError) as exc:
            raise PluginError(t("The manifest {path} cannot be read", path=path)) from exc
        if fields is None:
            return {}
        if not isinstance(fields, dict):
            raise PluginError(t("The manifest {path} cannot be read", path=path))
        return fields
    return {}


def _read_folder(folder: Path) -> Dict[str, bytes]:
    found: Dict[str, bytes] = {}
    for current, _dirs, filenames in os.walk(folder):
        for name in filenames:
            item = Path(current) / name
            relative = item.relative_to(folder).as_posix()
            if relative != MARKER:
                found[relative] = item.read_bytes()
    return found


def _diff(old: Dict[str, bytes], new: Dict[str, bytes]) -> Tuple[str, ...]:
    changes = []
    for path in sorted(set(old) | set(new)):
        if path not in new:
            changes.append(f"removed {path}")
        elif path not in old:
            changes.append(f"added {path}")
        elif old[path] != new[path]:
            changes.append(f"changed {path}")
    return tuple(changes)
