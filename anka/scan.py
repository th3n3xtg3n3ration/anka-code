# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Scan the whole project for security problems, rules first.

Stage one needs no model: each rule is a pattern with one example that must be found and one
look-alike that must not. The files are only read, never run. What was scanned is kept in the git
directory after each file, so a killed scan goes on, and a file that did not change is not read
again. Findings come worst first.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

from anka.review_guide import _git_file

STATE_FILE = "anka-scan-state.json"
LOCK_FILE = "anka-scan-state.lock"
MAX_FILE_BYTES = 300_000
SCANNED = (".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".php", ".java", ".go", ".rb")
SKIPPED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass(frozen=True)
class Rule:
    name: str
    severity: str
    pattern: "re.Pattern[str]"
    example: str  # Must be found.
    look_alike: str  # Must not be found.
    suffixes: tuple = SCANNED


RULES: List[Rule] = [
    Rule(
        "shell_string",
        "high",
        re.compile(
            r"shell\s*=\s*True.*(\bf[\"']|\.format\(|[\"']\s*\+|%\s*\()|(\bf[\"']|\.format\(|\+\s*\w).*shell\s*=\s*True"
        ),
        'subprocess.run(f"ls {folder}", shell=True)',
        'subprocess.run(["ls", folder])',
    ),
    Rule(
        "sql_string",
        "high",
        re.compile(
            r"\.(execute|executemany|query|raw)\(\s*(f[\"']|[\"'].*[\"']\s*(\+|%|\.format\())", re.I
        ),
        'cur.execute("SELECT * FROM t WHERE id=" + uid)',
        'cur.execute("SELECT * FROM t WHERE id=?", (uid,))',
    ),
    Rule(
        "html_string",
        "medium",
        re.compile(r"\.innerHTML\s*=\s*(?!\s*[\"']\s*[\"'])(?!\s*\w+\s*;)"),
        'el.innerHTML = "<b>" + name',
        "el.textContent = name",
        suffixes=(".js", ".jsx", ".ts", ".tsx", ".html", ".htm"),
    ),
    Rule(
        "unsafe_deserialize",
        "high",
        re.compile(
            r"\b(pickle|marshal|dill|shelve)\.loads?\(|\byaml\.load\((?!.*Loader\s*=\s*(yaml\.)?SafeLoader)"
        ),
        "obj = pickle.loads(blob)",
        "obj = json.loads(blob)",
        suffixes=(".py",),
    ),
    Rule(
        "certificate_check_off",
        "high",
        re.compile(
            r"verify\s*=\s*False|CERT_NONE|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true"
        ),
        "requests.get(url, verify=False)",
        "requests.get(url)",
    ),
    Rule(
        "weak_random_secret",
        "medium",
        # Only a value named like a secret: a random pick of a menu is not a credential.
        re.compile(
            r"(token|secret|passw|\bkey|nonce|salt)\w*\s*=.*\brandom\.(random|choice|randint|randrange|getrandbits)\(",
            re.I,
        ),
        "token = ''.join(random.choice(chars) for _ in range(20))",
        "pick = random.choice(menu)",
        suffixes=(".py",),
    ),
    Rule(
        "key_in_file",
        "high",
        re.compile(r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9]{20,}"),
        'key = "AKIA1234567890ABCDEF"',
        'key = os.environ["KEY"]',
    ),
    Rule(
        "path_from_input",
        "high",
        re.compile(r"\b(open|send_file|send_from_directory)\(.*(request\.|params\[|argv)"),
        'open(os.path.join(base, request.args["f"]))',
        'open(os.path.join(base, "config.txt"))',
    ),
    Rule(
        "open_permissions",
        "medium",
        re.compile(r"chmod\(.*0o?7[67][67]\b"),
        "os.chmod(path, 0o777)",
        "os.chmod(path, 0o600)",
    ),
]


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    path: str
    line: int
    text: str
    proven: bool = False  # Stage two: a test fails on the code, with the model's test.
    verdict: str = ""  # Stage two: "real", "not real", or empty when not judged.
    why: str = ""  # The model's reason, shortened.


def check_rules() -> None:
    """Each rule finds its example and not its look-alike; a broken rule stops the scan."""
    for rule in RULES:
        if not rule.pattern.search(rule.example):
            raise AssertionError(f"rule {rule.name} misses its example")
        if rule.pattern.search(rule.look_alike):
            raise AssertionError(f"rule {rule.name} finds its look-alike")


def scan_text(path: str, text: str) -> List[Finding]:
    found: List[Finding] = []
    suffix = os.path.splitext(path)[1]
    for number, line in enumerate(text.splitlines(), 1):
        for rule in RULES:
            if suffix in rule.suffixes and rule.pattern.search(line):
                found.append(Finding(rule.name, rule.severity, path, number, line.strip()[:200]))
    return found


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _files(root: Path):
    for current, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in SKIPPED_DIRS]
        for name in sorted(names):
            path = Path(current) / name
            if path.suffix in SCANNED and not path.is_symlink():
                if path.stat().st_size <= MAX_FILE_BYTES:
                    yield path


def _load(state_path: Optional[Path]) -> Dict[str, dict]:
    if state_path is None or not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(state_path: Path, state: Dict[str, dict]) -> None:
    temp = state_path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    temp.replace(state_path)


def scan_project(root: Path, state_path: Optional[Path] = None) -> List[Finding]:
    """Scan every text file under root. The state is written after each file; an unchanged file
    is taken from the state, not read again. Worst first; proven ones above the rest."""
    check_rules()
    state = _load(state_path)
    findings: List[Finding] = []
    for path in _files(root):
        relative = path.relative_to(root).as_posix()
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        known = state.get(relative)
        if known and known.get("digest") == digest:
            found = [Finding(**item) for item in known.get("findings", [])]
        else:
            text = raw.decode("utf-8", errors="replace")
            found = scan_text(relative, text)
            state[relative] = {"digest": digest, "findings": [asdict(item) for item in found]}
            if state_path is not None:
                _save(state_path, state)
        findings.extend(found)
    findings.sort(key=sort_key)
    return findings


def sort_key(item: Finding):
    """Proven first, then the real or unjudged, then not real; worst severity first in each."""
    return (
        0 if item.proven else 1,
        2 if item.verdict == "not real" else 1 if item.verdict == "real" else 1.5,
        SEVERITY_ORDER[item.severity],
        item.path,
        item.line,
    )


JUDGED = "__judgements__"


def judge_key(item: Finding, text: str) -> str:
    """Which judgement a finding has: its place, rule and line text, so an edit makes it new."""
    return f"{item.path}:{item.line}:{item.rule}:{_digest(text)[:12]}"


def state_file(root: Path) -> Optional[Path]:
    """The state lives in the git directory of the project; none outside a repository."""
    return _git_file(root, STATE_FILE)
