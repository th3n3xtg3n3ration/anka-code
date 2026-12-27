# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Secrets the agent can use but not see: kept in the system's key store, given to one command.

A secret is saved with ``anka secret set NAME`` in a terminal, where the value is typed hidden. The
model sees names only. A command that names a secret as $NAME gets its value as an environment
variable, and only when it runs in the sandbox without network: nothing else may carry the value
out. What the command prints is masked (see anka.agent.hidden). Without a key store, nothing is
saved, and nothing is pretended.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Sequence

from anka.cli.language import t

NAME = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
REFERENCE = re.compile(r"\$\{?([A-Z][A-Z0-9_]{1,63})\}?")
SERVICE = "anka_aios_secrets"
INDEX = "__names__"
MAX_VALUE = 4_096
# Names that would change how every command runs, whatever the user meant by them.
RESERVED = {"PATH", "HOME", "USER", "SHELL", "PWD", "LANG", "TMPDIR", "PYTEST_ADDOPTS", "IFS"}
RESERVED_PREFIXES = ("ANKA", "LD_", "DYLD_", "PYTHON", "BASH_", "ZDOTDIR")


class VaultError(RuntimeError):
    pass


class NoStore(VaultError):
    """This computer offers no key store at all, as on many servers; not one that is locked."""


def _keyring():
    try:
        import keyring
    except ImportError as exc:
        raise NoStore(t("no system key store is available, so no secret is saved")) from exc
    return keyring


def _names_saved() -> List[str]:
    try:
        raw = _keyring().get_password(SERVICE, INDEX)
    except VaultError:
        raise
    except Exception as exc:
        if type(exc).__name__ == "NoKeyringError":  # Named, for keyring may not be installed.
            raise NoStore(t("no system key store is available, so no secret is saved")) from exc
        raise VaultError(t("the system key store could not be read")) from exc
    try:
        found = json.loads(raw) if raw else []
    except ValueError:
        return []  # A broken index says nothing; the values stay where they are.
    return [item for item in found if isinstance(item, str) and NAME.fullmatch(item)]


def _write_names(names: Sequence[str]) -> None:
    _keyring().set_password(SERVICE, INDEX, json.dumps(sorted(set(names))))


def names() -> List[str]:
    """The names of the secrets saved, never their values."""
    return _names_saved()


def allowed_name(name: str) -> bool:
    return (
        bool(NAME.fullmatch(name))
        and name not in RESERVED
        and not name.startswith(RESERVED_PREFIXES)
    )


def save(name: str, value: str) -> None:
    if not allowed_name(name):
        raise VaultError(
            t(
                "a secret name is capitals, digits and _, like GITHUB_TOKEN, and not a name a command uses"
            )
        )
    if not value or len(value) > MAX_VALUE or "\n" in value or "\r" in value:
        raise VaultError(t("the value must be one line, not empty, and not too long"))
    try:
        _keyring().set_password(SERVICE, name, value)
        # Some stores accept a value and keep none: then nothing is saved, and it is said so.
        if _keyring().get_password(SERVICE, name) != value:
            raise VaultError(t("The system key store refused the value."))
        _write_names([*_names_saved(), name])
    except VaultError:
        raise
    except Exception as exc:
        raise VaultError(t("the system key store refused the value")) from exc


def remove(name: str) -> bool:
    if name not in _names_saved():
        return False
    try:
        _keyring().delete_password(SERVICE, name)
    except Exception:
        pass  # Gone from the index below is what counts for the user.
    _write_names([item for item in _names_saved() if item != name])
    return True


def referenced(command: str) -> List[str]:
    """Which saved secrets the command names as $NAME, in the order they are named."""
    if "$" not in command:
        return []  # Most commands name no secret, and need no key store at all.
    saved = set(names())
    found: List[str] = []
    for match in REFERENCE.finditer(command):
        name = match.group(1)
        if name in saved and name not in found and allowed_name(name):
            found.append(name)
    return found


def values(wanted: Sequence[str]) -> Dict[str, str]:
    """The values of the named secrets; a name without a value is left out, not guessed."""
    found: Dict[str, str] = {}
    for name in wanted:
        try:
            value: Optional[str] = _keyring().get_password(SERVICE, name)
        except Exception as exc:
            raise VaultError(t("the system key store could not be read")) from exc
        if value:
            found[name] = value
    return found
