# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules of the computer and of the company. Each layer can only narrow what the user may do.

Two files may sit in a system folder that only its administrator can write: ``computer.yaml``
and a signed ``company.yaml``, checked with ``company.yaml.sig`` and the keys in
``allowed_signers`` through ``ssh-keygen -Y verify``, which every system has.

A layer adds deny and ask rules, can lower the budget, and can keep the audit log on. It never
adds an allow rule. When the folder is trusted and one of its files is broken, unsigned, wrongly
signed, a symbolic link, or cannot be checked, Anka refuses to work at every door and says which
file and why. When the folder is not trusted (its owner or mode is wrong, or it is Windows), its
rules are not used and that is reported, because such a folder must not block the user.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from anka.cli.language import t

SIGNING_NAMESPACE = "anka-company"
COMPUTER_FILE = "computer.yaml"
COMPANY_FILE = "company.yaml"
SIGNATURE_FILE = "company.yaml.sig"
SIGNERS_FILE = "allowed_signers"
FILES = (COMPUTER_FILE, COMPANY_FILE, SIGNATURE_FILE, SIGNERS_FILE)


class RulesError(RuntimeError):
    """A trusted rules file is broken: work stops, and the message says which file and why."""


PERSON = re.compile(r"[A-Za-z0-9@._+-]{1,80}")


class FolderRule(BaseModel):
    """A folder of the project where a change needs the yes of one of the named people."""

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(min_length=1, max_length=200)
    people: List[str] = Field(min_length=1, max_length=50)

    @field_validator("folder")
    @classmethod
    def _inside_project(cls, value: str) -> str:
        # Only relative folders of the project: "." is the whole project, nothing else goes up.
        text = value.replace("\\", "/").strip()
        while text.startswith("./"):
            text = text[2:]
        text = text.rstrip("/") or "."
        parts = text.split("/")
        if text != "." and (text.startswith("/") or ".." in parts or ":" in text):
            raise ValueError("a folder of the approval rules is relative to the project")
        return text

    @field_validator("people")
    @classmethod
    def _names(cls, value: List[str]) -> List[str]:
        for name in value:
            if not PERSON.fullmatch(name):
                raise ValueError(f"{name!r} is not a name of a person in allowed_signers")
        return value


class Rules(BaseModel):
    """What one layer may say. Unknown keys are refused, so a typo is not a silent loosening."""

    model_config = ConfigDict(extra="forbid")

    deny: List[str] = Field(default_factory=list)
    ask: List[str] = Field(default_factory=list)
    max_usd_per_task: Optional[float] = Field(default=None, ge=0)
    audit: bool = False
    # Changes in these folders wait for a signed yes; see anka.company.approvals.
    approve: List[FolderRule] = Field(default_factory=list)
    # Models anybody may use, when the list is given; every layer's list must allow a model.
    models: Optional[List[str]] = None
    # False: no unattended run (queued tasks, `anka specs` runs) starts at all.
    unattended: bool = True


@dataclass(frozen=True)
class Layer:
    source: str  # "computer" or "company": shown to the user, never used to decide
    rules: Rules


@dataclass
class Reading:
    """What the folder gave: layers in use, notes for an untrusted folder, errors for a broken one."""

    layers: List[Layer]
    notes: List[str]
    errors: List[str]
    trusted: bool = False


def windows_program_data() -> str:
    """The ProgramData folder as Windows itself names it. Not the environment: a user can change
    that variable to an empty folder of their own. When Windows cannot say, work is refused.
    """
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    # FOLDERID_ProgramData, as Windows defines it.
    folder_id = GUID(
        0x62AB5D82,
        0xFDC1,
        0x4DC3,
        (ctypes.c_ubyte * 8)(0xA9, 0xDD, 0x07, 0x0D, 0x1D, 0x49, 0x5D, 0x97),
    )
    path = ctypes.c_wchar_p()
    try:
        get_path = ctypes.windll.shell32.SHGetKnownFolderPath  # type: ignore[attr-defined]
        result = get_path(ctypes.byref(folder_id), 0, None, ctypes.byref(path))
    except (AttributeError, OSError) as exc:
        raise RulesError("the ProgramData folder cannot be found, so no rules are used") from exc
    if result != 0 or not path.value:
        raise RulesError("the ProgramData folder cannot be found, so no rules are used")
    value = path.value
    ctypes.windll.ole32.CoTaskMemFree(path)  # type: ignore[attr-defined]
    return value


def machine_folder(platform: str = sys.platform, program_data: Optional[Callable] = None) -> Path:
    """Where the administrator of this computer keeps the files.

    On Windows the folder comes from the system; ``program_data`` lets tests stand in for it.
    Raises RulesError when Windows cannot say where it is.
    """
    if platform == "win32":
        ask = program_data or windows_program_data
        return Path(ask()) / "Anka"
    if platform == "darwin":
        return Path("/Library/Application Support/Anka")
    return Path("/etc/anka")


def _owned_and_closed(info: Callable, path: Path, label: str) -> Optional[str]:
    status = info(path)
    if status.st_uid != 0:
        return t("{label} is not owned by the administrator", label=label)
    if status.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return t("{label} can be written by other users", label=label)
    return None


def folder_problem(
    folder: Path, platform: str = sys.platform, info: Callable = os.stat
) -> Optional[str]:
    """Why the folder cannot be trusted, or None. The folder and every folder above it must be
    owned by root and not writable by others, so that nobody can swap a link on the way.
    Windows has no such check in the standard library, so its folder is never trusted.
    """
    if platform == "win32":
        return t(
            "the owner of a folder cannot be checked on Windows yet, so its rules are not used"
        )
    if os.path.islink(folder):
        return t("the folder is a symbolic link")
    try:
        problem = _owned_and_closed(info, folder, t("the folder {folder}", folder=folder))
        for parent in folder.parents:
            if problem:
                break
            if parent.is_dir():  # Follows links: /etc is a link on macOS, and it is root's.
                problem = _owned_and_closed(info, parent, t("the folder {folder}", folder=parent))
        return problem
    except OSError:
        return None  # No folder: nothing to narrow.


def file_problem(
    path: Path, platform: str = sys.platform, info: Callable = os.stat
) -> Optional[str]:
    """Why one file cannot be used, or None: a link, or not root's, or writable by others."""
    if platform == "win32":
        return None  # Covered by folder_problem: nothing is trusted there.
    if os.path.islink(path):
        return t("{name} is a symbolic link", name=path.name)
    return _owned_and_closed(info, path, path.name)


def signature_problem(
    data: bytes,
    signature: Path,
    signers: Path,
    which: Callable = shutil.which,
    runner: Callable = subprocess.run,
    namespace: str = SIGNING_NAMESPACE,
) -> Optional[str]:
    """None when a key in ``signers`` made ``signature`` for exactly ``data``, else the reason.

    Only ssh-keygen verifies it. The principals are read from the signers file and tried one by
    one; no shell is started, and the bytes go in on stdin.
    """
    tool = which("ssh-keygen")
    if not tool:
        return t("ssh-keygen is not installed, so the signed company file cannot be checked")
    try:
        lines = signers.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return t("allowed_signers cannot be read")
    principals = [
        line.split()[0] for line in lines if line.strip() and not line.lstrip().startswith("#")
    ]
    for principal in principals:
        result = runner(
            [
                tool,
                "-Y",
                "verify",
                "-f",
                str(signers),
                "-I",
                principal,
                "-n",
                namespace,
                "-s",
                str(signature),
            ],
            input=data,
            capture_output=True,
            timeout=30,
        )
        if result.returncode == 0:
            return None
    return t("no key in allowed_signers signed this file")


def _parse(data: bytes, label: str) -> Tuple[Optional[Rules], Optional[str]]:
    """Parse the bytes that were given, so that what was checked is what is used."""
    try:
        raw = yaml.safe_load(data.decode("utf-8")) or {}
        if not isinstance(raw, dict):
            return None, t("{label} must hold rules such as deny: and budget", label=label)
        return Rules.model_validate(raw), None
    except (UnicodeDecodeError, yaml.YAMLError, ValidationError, ValueError) as exc:
        return None, t(
            "{label} is not valid: {error}", label=label, error=" ".join(str(exc).split())[:300]
        )


def _exists(path: Path) -> bool:
    """Whether the path is there. A path the user may not look at is an error, never "missing":
    a rules file that cannot be seen would otherwise drop its rules in silence.
    """
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False


def read_folder(
    folder: Path,
    platform: str = sys.platform,
    info: Callable = os.stat,
    which: Callable = shutil.which,
) -> Reading:
    """Read the layers of one folder. Never raises; the caller decides what the errors mean."""
    reading = Reading([], [], [])
    try:
        _read_folder(folder, platform, info, which, reading)
    except PermissionError as exc:
        where = Path(exc.filename) if exc.filename else folder
        sentence = t(
            "{where} cannot be read: the administrator has to make it readable", where=where
        )
        if reading.trusted:
            reading.errors.append(f"{sentence}.")
        else:
            reading.notes.append(
                t("Rules in {folder} are not used: {sentence}.", folder=folder, sentence=sentence)
            )
    return reading


def _read_folder(
    folder: Path,
    platform: str,
    info: Callable,
    which: Callable,
    reading: Reading,
) -> None:
    if not _exists(folder) or not folder.is_dir():
        return
    problem = folder_problem(folder, platform, info)
    if problem:
        reading.notes.append(
            t("Rules in {folder} are not used: {problem}.", folder=folder, problem=problem)
        )
        return
    reading.trusted = True
    present = {name for name in FILES if _exists(folder / name)}
    for name in sorted(present):
        problem = file_problem(folder / name, platform, info)
        if problem:
            reading.errors.append(
                t("{name} cannot be used: {problem}.", name=name, problem=problem)
            )
    if COMPUTER_FILE in present and not reading.errors:
        rules, error = _parse((folder / COMPUTER_FILE).read_bytes(), COMPUTER_FILE)
        if rules is not None:
            reading.layers.append(Layer("computer", rules))
        else:
            reading.errors.append(t("Computer rules cannot be used: {error}.", error=error))
    if COMPANY_FILE in present and not reading.errors:
        if SIGNATURE_FILE not in present:
            reading.errors.append(t("Company rules cannot be used: the signature file is missing."))
        elif SIGNERS_FILE not in present:
            reading.errors.append(t("Company rules cannot be used: allowed_signers is missing."))
        else:
            data = (folder / COMPANY_FILE).read_bytes()
            problem = signature_problem(
                data, folder / SIGNATURE_FILE, folder / SIGNERS_FILE, which=which
            )
            if problem:
                reading.errors.append(
                    t("Company rules cannot be used: {problem}.", problem=problem)
                )
            else:
                rules, error = _parse(data, COMPANY_FILE)
                if rules is not None:
                    reading.layers.append(Layer("company", rules))
                else:
                    reading.errors.append(t("Company rules cannot be used: {error}.", error=error))
    return


def read_layers(
    folder: Path, platform: str = sys.platform, info: Callable = os.stat
) -> Tuple[List[Layer], List[str]]:
    """Layers and notes of one folder, for callers that only show them."""
    reading = read_folder(folder, platform, info)
    return reading.layers, reading.notes + reading.errors


def narrow(settings: Any, layers: Iterable[Layer]) -> Any:
    """Add the layers to loaded settings: the one place where the computer's and the company's
    rules meet the user's. Every reader of the settings gets the result.
    """
    for layer in layers:
        rules = layer.rules
        settings.permissions.deny = [*settings.permissions.deny, *rules.deny]
        settings.permissions.ask = [*settings.permissions.ask, *rules.ask]
        if rules.max_usd_per_task is not None:
            # 0 is the strictest limit, not "no limit", so the lower number always wins.
            settings.budget.max_usd_per_task = min(
                settings.budget.max_usd_per_task, rules.max_usd_per_task
            )
        if rules.audit:
            settings.audit = True
    return settings


_CACHE: dict = {}


def _stamp(folder: Path) -> tuple:
    parts = []
    for name in ("",) + FILES:
        path = folder / name if name else folder
        try:
            status = os.lstat(path)
            parts.append(
                (
                    name,
                    status.st_ino,
                    status.st_mtime_ns,
                    status.st_size,
                    status.st_uid,
                    status.st_mode,
                )
            )
        except OSError:
            parts.append((name, None))
    return tuple(parts)


def reading_for_run(folder: Optional[Path] = None) -> Reading:
    """The reading of the machine's folder, read again only when one of its files changed."""
    if folder is None:
        try:
            folder = machine_folder()
        except RulesError as exc:  # Work stops, and `anka company status` says why.
            return Reading([], [], [str(exc)])
    key = (str(folder), _stamp(folder))
    if _CACHE.get("key") != key:
        _CACHE["key"] = key
        _CACHE["value"] = read_folder(folder)
    return _CACHE["value"]


def layers_for_run(folder: Optional[Path] = None) -> Tuple[List[Layer], List[str]]:
    """The layers in use and the notes; raises RulesError when a trusted file is broken.

    The branded build's preset is one more layer here, so that every door gets it.
    """
    reading = reading_for_run(folder)
    if reading.errors:
        raise RulesError(" ".join(reading.errors))
    from anka.company import brand  # Imported here: brand reads this module.

    extra, notes = brand.layers()
    return [*reading.layers, *extra], [*reading.notes, *notes]


def apply_layers(settings: Any, folder: Optional[Path] = None) -> Any:
    layers, _notes = layers_for_run(folder)
    return narrow(settings, layers)


def ceiling() -> Optional[float]:
    """The lowest budget that a layer sets, or None. Raises RulesError when a layer is broken."""
    layers, _notes = layers_for_run()
    limits = [
        layer.rules.max_usd_per_task for layer in layers if layer.rules.max_usd_per_task is not None
    ]
    return min(limits) if limits else None


def cap_budget(value: float) -> float:
    """A budget asked for by a command, a queue task or a request, never above a layer's limit."""
    limit = ceiling()
    return value if limit is None else min(value, limit)


def start_line() -> Optional[str]:
    """The one line shown at the start of the console, the window and `anka run` when the
    machine's rules folder is not trusted; None when there is nothing to say."""
    reading = reading_for_run()
    return reading.notes[0] if reading.notes else None


class ModelRefused(RuntimeError):
    """The rules allow other models: the work is not sent to the one named."""

    def __init__(self, model: str) -> None:
        from anka.cli.language import t  # Imported here: the language table is large.

        super().__init__(t("The rules do not allow the model {model}.", model=model))
        self.model = model


def denied_here(rule: str) -> Optional[str]:
    """The plain sentence when a layer's deny list names ``rule`` (such as "publish"); else None.

    Used by the work the rules name by a word of their own, where no command pattern fits.
    """
    layers, _notes = layers_for_run()
    if any(rule in layer.rules.deny for layer in layers):
        from anka.cli.language import t  # Imported here: the language table is large.

        what = {"publish": t("publishing"), "commit": t("committing")}.get(rule, rule)
        return t("A company or computer rule does not allow {what}.", what=what)
    return None


def check_model(model: str) -> None:
    """Raises ModelRefused when a layer's list of models does not allow ``model``.

    Used where a model is called without the gateway: pictures and speech.
    """
    if not model_allowed(model):
        raise ModelRefused(model)


def model_allowed(model: str) -> bool:
    """Whether every layer that names a list of models allows this one.

    Raises RulesError when a trusted rules file is broken, so that no request goes out unchecked.
    """
    layers, _notes = layers_for_run()
    for layer in layers:
        listed = layer.rules.models
        if listed is not None and model not in listed:
            return False
    return True


def allowed_models() -> Optional[List[str]]:
    """The models every layer allows, or None when no layer names a list."""
    layers, _notes = layers_for_run()
    lists = [set(layer.rules.models) for layer in layers if layer.rules.models is not None]
    if not lists:
        return None
    return sorted(set.intersection(*lists))


def unattended_refusal(what: str) -> Optional[str]:
    """The plain sentence when a rule forbids this work to start without the user; else None.

    Every way work starts without the user asks here first: a turn, an autonomous run, the queue,
    a standing order, a timer, a web call, a held proposal, or work another session passed on.
    """
    if unattended_allowed():
        return None
    from anka.cli.language import t  # Imported here: the language table is large.

    return t("A company or computer rule does not allow {what} to run without you.", what=what)


def unattended_allowed() -> bool:
    """False when a layer forbids unattended runs."""
    layers, _notes = layers_for_run()
    return all(layer.rules.unattended for layer in layers)


def keeps_audit_on() -> bool:
    """Whether a layer keeps the audit log on, so that turning it off is refused."""
    layers, _notes = layers_for_run()
    return any(layer.rules.audit for layer in layers)
