# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Outside programs that pass on the owner's approval: paired by a one-time code, with two rights.

`anka pair NAME` gives a named program a one-time code: good for five minutes, and one wrong try.
The program gives the code to the local API (127.0.0.1 only) and gets a token back, once. Here the
token is kept only as a hash, bound to the name and to two rights: "see questions" and "answer
questions". All claims together are limited to five a minute, so that no page or program can burn codes.

A paired program sees only the questions a chat may answer too (anka/execution/away_answers.py), with
their full text; keys are hidden, and anything else goes to the computer. It answers with "allow"
(once) or "no", never "always", and never a settings, key or full access question. While company
rules are in force every answer stays at the computer. Each answer and refusal is in the audit log with
the name of the program. The code and the token are never written to the audit log.

A request that comes from a page in a browser (it carries an Origin or Sec-Fetch-Site header) is refused,
and claims and answers must be sent as JSON.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from anka.cli.language import t
from anka.execution import away_answers
from anka.execution.filelock import exclusive
from anka.workspace import atomic_write, config_root

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}")
DIGEST = re.compile(r"[0-9a-f]{64}")
RIGHTS = ("see questions", "answer questions")
VERBS = {"allow": True, "no": False}
CODE_SECONDS = 300.0
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # No I, L, O, 0 or 1: nothing to misread.
CODE_LENGTH = 8
TOKEN_BYTES = 32
# An answer holds as long as one from the chat: ten minutes, for that one action.
GRANT_SECONDS = 600.0
MAX_QUESTIONS = 20
CLAIM_LIMIT = 5  # Claims (right or wrong) in all, in this window.
CLAIM_WINDOW = 60.0
LOOPBACK_NAMES = frozenset({"localhost"})
DAMAGED = "pairs.damaged.json"
# Plain sentences for the console, shown once after a change (a damaged file moved aside).
NOTICES: List[str] = []


class PairError(Exception):
    """A pairing or an answer that is not allowed; the text is for the person who asked."""


class PairLimited(PairError):
    """Too many claims in the last minute: nothing is checked, and no code is used up."""


def valid_name(value: Any) -> str:
    """The program's name, as it is kept and shown: short, plain, and never empty."""
    text = str(value or "").strip()
    if not NAME.fullmatch(text):
        raise PairError(
            t("A name is one to forty letters, digits, spaces, dots, dashes or underscores")
        )
    return text


def take_notices() -> List[str]:
    """What happened to the pairing file since the last call, in plain sentences."""
    found = list(NOTICES)
    NOTICES.clear()
    return found


def api_installed() -> bool:
    """Whether the local API can run here: its packages (the api extra) are installed."""
    return all(importlib.util.find_spec(name) is not None for name in ("fastapi", "uvicorn"))


def needs_api_text() -> str:
    """What to say when the local API cannot run: the install line, in the language now in use."""
    return t('To pair programs, install the API part first: pip install "anka-code[api]"')


def company_in_force() -> bool:
    """Company rules in force: answers stay at the computer."""
    return away_answers._company_in_force()


def _folder() -> Path:
    return config_root() / "pairs"


def _store_path() -> Path:
    return _folder() / "pairs.json"


def _audit_path() -> Path:
    return _folder() / "audit.log"


def _digest(value: str, salt: str = "") -> str:
    return hashlib.sha256((salt + value).encode("utf-8")).hexdigest()


def _now() -> float:
    return time.time()


def _empty() -> Dict[str, Any]:
    return {"codes": [], "pairs": [], "attempts": []}


def _load() -> "tuple[Dict[str, Any], bool]":
    """The stored data, and whether the file exists but cannot be read as it should be."""
    try:
        text = _store_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty(), False
    except OSError:
        return _empty(), True
    try:
        data = json.loads(text)
    except ValueError:
        return _empty(), True
    if not isinstance(data, dict):
        return _empty(), True
    return {
        "codes": [item for item in data.get("codes", []) if isinstance(item, dict)],
        "pairs": [item for item in data.get("pairs", []) if isinstance(item, dict)],
        "attempts": [float(item) for item in data.get("attempts", []) if _is_number(item)],
    }, False


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def _read() -> Dict[str, Any]:
    """For reading only: a damaged file is answered as empty and not changed."""
    return _load()[0]


def _read_for_write() -> Dict[str, Any]:
    """For changing: a damaged file is moved aside once, and that is said, never written over."""
    data, damaged = _load()
    if damaged:
        folder = _folder()
        target = folder / DAMAGED
        os.replace(_store_path(), target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        NOTICES.append(
            t(
                "The pairing file could not be read, so it was moved to {file}. The programs paired before are no longer paired.",
                file=str(target),
            )
        )
        _append_audit("pairs", "damaged_moved")
    return data


def _write(data: Dict[str, Any]) -> None:
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(_store_path(), json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def _lock() -> Any:
    return exclusive(_folder() / "pairs.lock")


def audit(name: str, action: str, **fields: Any) -> None:
    """One line of the audit log: when, which program, what happened. Never a code or a token."""
    with _lock():
        _append_audit(name, action, **fields)


def _append_audit(name: str, action: str, **fields: Any) -> None:
    line = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "name": name,
        "action": action,
    }
    line.update({key: value for key, value in fields.items() if value not in (None, "")})
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(_audit_path(), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def audit_lines(limit: int = 50) -> List[Dict[str, Any]]:
    try:
        lines = _audit_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = []
    for line in lines[-limit:]:
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found


def web_refused(headers: Mapping[str, str], need_json: bool) -> str:
    """Why a request must not be answered: "page" when a browser page sent it, "json" when a claim or
    an answer is not sent as JSON, or "" when it may go on."""
    lower = {str(key).lower(): str(value) for key, value in headers.items()}
    if "origin" in lower or lower.get("sec-fetch-site", "none") != "none":
        return "page"
    if need_json and not lower.get("content-type", "").lower().startswith("application/json"):
        return "json"
    return ""


# Codes ----------------------------------------------------------------------


def new_code(name: str, now: Optional[float] = None) -> str:
    """A code for one program, replacing any code it had; shown once, to the person at this terminal."""
    name = valid_name(name)
    moment = _now() if now is None else now
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    salt = secrets.token_hex(16)
    with _lock():
        data = _read_for_write()
        data["codes"] = [item for item in data["codes"] if item.get("name") != name]
        data["codes"].append(
            {
                "name": name,
                "salt": salt,
                "digest": _digest(code, salt),
                "created": moment,
            }
        )
        _write(data)
    return f"{code[:4]}-{code[4:]}"


def claim(name: str, code: str, now: Optional[float] = None) -> str:
    """The token for a program with its code, once. A wrong code uses up the one try."""
    name = valid_name(name)
    moment = _now() if now is None else now
    typed = re.sub(r"[\s-]", "", str(code or "")).upper()
    with _lock():
        data = _read_for_write()
        recent = [item for item in data["attempts"] if moment - float(item) < CLAIM_WINDOW]
        if len(recent) >= CLAIM_LIMIT:
            data["attempts"] = recent
            _write(data)
            limited = True
        else:
            limited = False
            recent.append(moment)
            data["attempts"] = recent
            waiting = [item for item in data["codes"] if item.get("name") == name]
            expired = not waiting or moment - float(waiting[0].get("created", 0)) >= CODE_SECONDS
            if expired:
                _write(data)
                right = None
            else:
                entry = waiting[0]
                data["codes"] = [item for item in data["codes"] if item is not entry]
                right = hmac.compare_digest(
                    _digest(typed, str(entry.get("salt", ""))), str(entry.get("digest", ""))
                )
                token = ""
                if right:
                    token = secrets.token_urlsafe(TOKEN_BYTES)
                    data["pairs"] = [item for item in data["pairs"] if item.get("name") != name]
                    data["pairs"].append(
                        {
                            "name": name,
                            "digest": _digest(token),
                            "rights": list(RIGHTS),
                            "created": moment,
                        }
                    )
                _write(data)  # A wrong code is gone too: one wrong try is all it gets.
    # The log is written after the lock is let go: writing it takes the same lock.
    if limited:
        audit(name, "rate_limited")
        raise PairLimited(t("Too many tries. Wait a minute, then try again."))
    if right is None:
        audit(name, "no_code")
        raise PairError(
            t("There is no code for {name}, or it is over five minutes old.", name=name)
        )
    if not right:
        audit(name, "code_wrong")
        raise PairError(t("The code is wrong. It is gone now: ask for a new one."))
    audit(name, "paired")
    return token


# Tokens ---------------------------------------------------------------------


def find(token: str) -> Optional[Dict[str, Any]]:
    """The pair that holds this token, with its name and rights; None for any other token."""
    if not isinstance(token, str) or not token or len(token) > 200:
        return None
    wanted = _digest(token)
    for item in _read()["pairs"]:
        if hmac.compare_digest(str(item.get("digest", "")), wanted):
            rights = [right for right in item.get("rights", []) if right in RIGHTS]
            return {"name": str(item.get("name", "")), "rights": rights}
    return None


def listing() -> List[Dict[str, Any]]:
    return [
        {
            "name": str(item.get("name", "")),
            "rights": [right for right in item.get("rights", []) if right in RIGHTS],
            "created": float(item.get("created", 0) or 0),
        }
        for item in _read()["pairs"]
    ]


def remove(name: str) -> bool:
    name = valid_name(name)
    with _lock():
        data = _read_for_write()
        kept = [item for item in data["pairs"] if item.get("name") != name]
        if len(kept) == len(data["pairs"]):
            _write(data)
            return False
        data["pairs"] = kept
        _write(data)
    audit(name, "removed")
    return True


def is_loopback(host: Any) -> bool:
    """Whether a caller is on this computer: the API listens here only, and answers no other."""
    if not isinstance(host, str):
        return False
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# Questions ------------------------------------------------------------------


def _waiting(workspace: Path) -> List[Any]:
    from anka.kernel.store import WAITING, TaskStore

    return [
        row
        for row in TaskStore().list(workspace, limit=50)
        if row.status == WAITING and row.question
    ]


def questions(workspace: Path, pair: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The waiting questions this program may see, with their full text. Others are not listed."""
    if "see questions" not in pair.get("rights", []):
        raise PairError(t("This program may not see questions"))
    if company_in_force():
        return []  # Company rules: every answer stays at the computer, so nothing is offered.
    from anka.execution.parking import fingerprint

    found: List[Dict[str, Any]] = []
    for row in _waiting(workspace):
        if away_answers.eligible_reason(row.question, workspace):
            continue
        sentence = away_answers.chat_sentence(row.question, workspace)
        if sentence is None:
            continue
        found.append({"task": row.id, "fingerprint": fingerprint(row.question), "text": sentence})
        if len(found) >= MAX_QUESTIONS:
            break
    return found


def answer(workspace: Path, pair: Dict[str, Any], digest: str, verb: str) -> str:
    """Allow once, or refuse, the question with this fingerprint. Every check runs again here."""
    name = str(pair.get("name", ""))
    if "answer questions" not in pair.get("rights", []):
        audit(name, "refused", reason="right")
        raise PairError(t("This program may not answer questions"))
    if verb not in VERBS or not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        audit(name, "refused", reason="bad")
        raise PairError(t("Say allow or no, and the question as it is shown"))
    from anka.execution.parking import fingerprint
    from anka.kernel.store import TaskStore

    gone = t("That question changed or is gone. Answer it at the computer.")
    if company_in_force():
        audit(name, "refused", reason="company")
        raise PairError(t("Company rules are in force: answers stay at the computer."))
    row = next((item for item in _waiting(workspace) if fingerprint(item.question) == digest), None)
    if row is None:
        audit(name, "refused", reason="gone")
        raise PairError(gone)
    reason = away_answers.eligible_reason(row.question, workspace)
    if reason or away_answers.chat_sentence(row.question, workspace) is None:
        audit(
            name,
            "refused",
            reason=reason or "shown_at_computer",
            task=row.id,
            fingerprint=digest,
        )
        raise PairError(t("This question is answered at the computer."))
    allow = VERBS[verb]
    try:
        TaskStore().answer(row.id, allow, origin=f"pair:{name}", grant_seconds=GRANT_SECONDS)
    except ValueError as exc:  # It was answered or stopped meanwhile.
        audit(name, "refused", reason="gone", task=row.id)
        raise PairError(gone) from exc
    audit(name, "answered", verb=verb, task=row.id, fingerprint=digest)
    return t("Allowed once.") if allow else t("Refused.")
