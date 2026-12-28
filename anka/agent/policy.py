# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules for what must never happen, what is asked about, and what needs no question.

Deny beats ask beats allow. The rules guard against mistakes of a model. They are no boundary
against code that sets out to get around them: that is what the sandbox is for.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any, Callable, List, Optional, Pattern, Sequence, Tuple
from urllib.parse import urlsplit

from anka.cli.config.manager import ConfigError
from anka.cli.language import t

LEVELS = ("deny", "ask", "allow")
KINDS = ("command", "edit", "fetch", "mcp")
USER, PROJECT, COMMAND_LINE = "your settings", "the project's .anka.yaml", "the command line"
COMPANY = "your company's rules"  # A rule a company layer added to the user's own lists.
# Why a verdict fell, where it is not simply a rule that fits.
UNCLEAR, HIDDEN, NARROWED = "unclear", "hidden", "narrowed"
MAX_DEPTH = 6
MAX_WORDS = 200

KIND_AHEAD = re.compile(r"([A-Za-z_]+):(.*)", re.DOTALL)
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-]")
WILDCARD = re.compile(r"[*?\[]")
KEYWORDS = {"if", "then", "elif", "else", "fi", "do", "done", "while", "until", "!", "time"}
TEST_WORDS = {"[", "[[", "]", "]]"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ash", "fish", "csh", "tcsh", "mksh", "yash"}
# Programs that start the command named after their own options.
WRAPPERS = {
    *("env", "command", "builtin", "exec", "nohup", "setsid", "stdbuf", "nice", "ionice"),
    *("chrt", "timeout", "sudo", "doas", "caffeinate", "unbuffer", "xargs", "parallel", "watch"),
    *("flock", "busybox", "toybox", "strace", "ltrace", "arch", "chroot", "rlwrap", "script"),
    *("npx", "pnpx", "bunx", "uvx", "uv", "poetry", "pipenv", "pdm", "hatch", "rye", "conda"),
    *("mamba", "pixi", "bundle", "direnv", "dotenv", "chronic", "torsocks", "proxychains"),
}
# They get more words from standard input.
FED = {"xargs", "parallel"}
INTERPRETERS = re.compile(
    r"(python[\d.]*|pypy\d*|node|nodejs|deno|bun|perl|ruby|php|lua|osascript|tclsh|rscript|"
    r"pwsh|powershell|g?awk|mawk|nawk)"
)
INLINE_CODE = {"-c", "-e", "-r", "-p", "--eval", "--print", "--command", "eval"}


class Vague(str):
    """A word whose final value only the shell knows: it holds a variable or a pattern."""


@dataclass(frozen=True)
class Rule:
    """One line of deny, ask or allow."""

    level: str
    kind: str
    pattern: str
    source: str
    # As it was written.
    text: str
    # Of a command: "" for any, "write" for what may change files, "net" for what may reach
    # the hosts of sandbox.allowed_hosts, "full" for what leaves the sandbox.
    access: str = ""

    def __str__(self) -> str:
        return f'"{self.text}" ({self.level}, from {self.source})'

    @property
    def loose(self) -> bool:
        """Deny and ask err on the side of fitting, allow on the side of not fitting."""
        return self.level != "allow"


def parse_rule(text: Any, level: str, source: str) -> Rule:
    """Read one rule; a word and a colon in front say what it is about."""
    written = " ".join(str(text).split())
    kind, access, pattern = "command", "", written
    match = KIND_AHEAD.fullmatch(written)
    if match:
        word, pattern = match.group(1).lower(), match.group(2).strip()
        if word in {"write", "net", "full"}:
            access = word
        elif word in KINDS:
            kind = word
        else:
            # A misspelled "fetch:" must not quietly become a rule that fits no command.
            raise ValueError(
                f'{source}: the rule "{written}" begins with "{word}:", which is none of '
                f"{', '.join(KINDS)}, write, net, full. Put command: in front if it is a command"
            )
    if not pattern:
        raise ValueError(f'{source}: the rule "{written}" names nothing')
    return Rule(level, kind, pattern, source, written, access)


@dataclass
class Verdict:
    """What the rules say about one action."""

    # "deny", "ask", "allow", or nothing where no rule speaks.
    level: str = ""
    rule: Optional[Rule] = None
    why: str = ""

    @property
    def said(self) -> str:
        """Who decided, for the model and for logs."""
        if self.why not in ("", NARROWED, UNCLEAR, HIDDEN):
            return self.why  # A reason that a rule of Anka gives in words of its own.
        if self.why == NARROWED:
            return "--allow on the command line names all that may happen, and this is not in it"
        if self.why == UNCLEAR:
            return (
                "the command cannot be taken apart with certainty (variables, patterns, or a "
                f"command that comes from elsewhere), and the rule {self.rule} may apply"
            )
        if self.why == HIDDEN:
            return f"the words of the rule {self.rule} stand in text that would be run as code"
        return f"the rule {self.rule}"


class Policy:
    """The rules of the user, of the project, and of the command line, as one."""

    def __init__(
        self,
        rules: Sequence[Rule] = (),
        only: Sequence[Rule] = (),
        ignored: Sequence[str] = (),
        locked: Sequence[str] = (),
    ) -> None:
        self.rules = list(rules)
        # The never_write globs: they are deny rules for edits, and commands may not write them.
        self.locked = list(locked)
        # From --allow: where a kind has any, nothing else of that kind may happen.
        self.only = list(only)
        # Allow rules that a project brought along; they count for nothing.
        self.ignored = list(ignored)

    def narrowed(self, deny: Sequence[str] = (), allow: Sequence[str] = ()) -> "Policy":
        """Add what the command line asks for. It can only take rights away."""
        rules = [*self.rules, *(parse_rule(text, "deny", COMMAND_LINE) for text in deny)]
        only = [*self.only, *(parse_rule(text, "allow", COMMAND_LINE) for text in allow)]
        return Policy(rules, only, self.ignored, self.locked)

    def _of(self, kind: str, level: str) -> List[Rule]:
        return [rule for rule in self.rules if rule.kind == kind and rule.level == level]

    def _decide(self, kind: str, fits: Callable[[Rule], bool]) -> Verdict:
        for rule in self._of(kind, "deny"):
            if fits(rule):
                return Verdict("deny", rule)
        only = [rule for rule in self.only if rule.kind == kind]
        if only and not any(fits(rule) for rule in only):
            return Verdict("deny", why=NARROWED)
        for level in ("ask", "allow"):
            for rule in self._of(kind, level):
                if fits(rule):
                    return Verdict(level, rule)
        return Verdict()

    def edit(self, relative: str) -> Verdict:
        """Whether the editing tools may touch this file of the project."""
        path = unicodedata.normalize("NFC", relative)
        return self._decide(
            "edit", lambda rule: bool(_path_pattern(rule.pattern, rule.loose).fullmatch(path))
        )

    def fetch(self, url: str) -> Verdict:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        try:
            port = parts.port
        except ValueError:
            port = None
        return self._decide("fetch", lambda rule: _host_fits(rule, host, port))

    def mcp(self, server: str, tool: str) -> Verdict:
        def fits(rule: Rule) -> bool:
            pattern = rule.pattern if ":" in rule.pattern else f"{rule.pattern}:*"
            name = f"{server}:{tool}"
            if rule.loose:
                pattern, name = pattern.lower(), name.lower()
            return fnmatchcase(name, pattern)

        return self._decide("mcp", fits)

    def command(self, command: str, access: str = "write") -> Verdict:
        """Whether a shell command may run with this access: "read", "write" or "full"."""
        from anka.agent import danger  # It reads commands with this module's parser.

        refused = danger.refusal(command)
        if refused:
            return Verdict("deny", why=refused)
        taken = take_apart(command)
        strict = [rule for rule in self.rules if rule.kind == "command" and _concerns(rule, access)]
        text = f"{command}\n{' '.join(' '.join(words) for words in taken.tried)}".lower()
        doubt: Optional[Verdict] = None
        found: Optional[Verdict] = None
        for level in ("deny", "ask"):
            for rule in (rule for rule in strict if rule.level == level):
                hits = {_hits(rule, words) for words in [*taken.tried, command.split()]}
                if "yes" in hits:
                    found = found or Verdict(level, rule)
                elif taken.hides and _literal(rule).search(text):
                    found = found or Verdict(level, rule, HIDDEN)
                elif "maybe" in hits or not taken.certain:
                    doubt = doubt or Verdict("ask", rule, UNCLEAR)
            if found is not None:
                return found
            if level == "deny":
                only = [rule for rule in self.only if rule.kind == "command"]
                if only and _covering(only, taken, access) is None:
                    return Verdict("deny", why=NARROWED)
        if doubt is not None:
            return doubt
        allowed = _covering(self._of("command", "allow"), taken, access)
        # What /undo cannot take back is asked about, unless the user named that exact command.
        undo = danger.undoable(command)
        named = [allowed, _covering(self.only, taken, access)]
        if undo and not any(rule and not WILDCARD.search(rule.pattern) for rule in named):
            return Verdict("ask", allowed, t("this cannot be undone: {what}", what=undo))
        return Verdict("allow", allowed) if allowed is not None else Verdict()


def _concerns(rule: Rule, access: str) -> bool:
    """Whether a deny or ask rule speaks about a command with this access."""
    if rule.level == "allow":
        return False
    if rule.access == "write":  # Network access may change files as well.
        return access in {"write", "net", "full"}
    if rule.access == "net":
        return access in {"net", "full"}
    return not rule.access or access == "full"


def _covering(rules: Sequence[Rule], taken: "Taken", access: str) -> Optional[Rule]:
    """Return a rule when every command in the text is one that these rules name.

    Only plain commands count: with a variable, a pattern or a redirection, the same words
    can do something else. Leaving the sandbox takes a rule that says "full:". Network access
    takes one that says "net:" or "full:": rules written before network access existed, with
    no word in front, never grant it.
    """
    if not taken.plain or not taken.certain or not taken.simple:
        return None
    if access == "net":
        usable = [rule for rule in rules if rule.access in {"net", "full"}]
    else:
        usable = [rule for rule in rules if rule.access == "full" or access != "full"]
    first: Optional[Rule] = None
    for words in taken.simple:
        written = " ".join(words)
        fitting = next(
            (
                rule
                for rule in usable
                if fnmatchcase(written, rule.pattern)
                or (rule.pattern.endswith(" *") and written == rule.pattern[:-2])
            ),
            None,
        )
        if fitting is None:
            return None
        first = first or fitting
    return first


def _name(program: str) -> str:
    return program.replace("\\", "/").rpartition("/")[2]


def _hits(rule: Rule, words: Sequence[str]) -> str:
    """Return "yes" when a deny or ask rule fits these words, "maybe" when it could."""
    if not words:
        return ""
    if isinstance(words[0], Vague):
        return "maybe"
    pattern = rule.pattern.lower()
    wanted = pattern.split()
    arguments = [word.lower() if not isinstance(word, Vague) else word for word in words[1:]]
    # An absolute path names the same program, and so does another case where the file
    # system does not tell them apart.
    names = {words[0].lower(), _name(words[0]).lower()}
    answer = ""
    for name in names:
        if not fnmatchcase(name, wanted[0]) and len(wanted) > 1:
            continue
        for start in range(len(arguments) + 1):
            # Options, and one value each, may stand before the words a rule names:
            # "git -C elsewhere push" is "git push".
            if not all(
                arguments[index].startswith("-") or (index and arguments[index - 1].startswith("-"))
                for index in range(start)
            ):
                break
            rest = arguments[start:]
            written = " ".join([name, *rest])
            if fnmatchcase(written, pattern) or (
                pattern.endswith(" *") and written == pattern[:-2]
            ):
                return "yes"
            for index, word in enumerate(wanted[1:]):
                if index >= len(rest):
                    break
                if isinstance(rest[index], Vague):
                    answer = "maybe"
                    break
                if not fnmatchcase(rest[index], word):
                    break
    return answer


def _literal(rule: Rule) -> Pattern[str]:
    """Find the fixed words of a rule inside other text, such as code for an interpreter."""
    fixed = WILDCARD.split(rule.pattern.lower())[0].split()
    if not fixed or len("".join(fixed)) < 2:
        return re.compile(r"(?!)")
    whole = r"(?![\w-])" if not WILDCARD.search(rule.pattern) else ""
    return re.compile(r"(?<![\w.-])" + r"[\s'\",+]+".join(map(re.escape, fixed)) + whole)


def _path_pattern(pattern: str, loose: bool) -> Pattern[str]:
    """Like .gitignore: "*" stays inside a folder, "**" crosses them, a bare name fits anywhere."""
    text = unicodedata.normalize("NFC", pattern).replace("\\", "/")
    anchored = "/" in text.rstrip("/")
    text, out, index = text.strip("/"), "", 0
    while index < len(text):
        if text.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif text.startswith("**", index):
            out, index = out + ".*", index + 2
        elif text[index] in "*?":
            out, index = out + ("[^/]*" if text[index] == "*" else "[^/]"), index + 1
        else:
            out, index = out + re.escape(text[index]), index + 1
    # Upper and lower case are one file on many disks, so deny does not tell them apart.
    return re.compile(
        f"{'' if anchored else '(?:.*/)?'}{out}(?:/.*)?", re.IGNORECASE if loose else 0
    )


def _host_fits(rule: Rule, host: str, port: Optional[int]) -> bool:
    name, wanted = rule.pattern.lower().rstrip("."), ""
    if name.count(":") == 1 and name.rpartition(":")[2].isdigit():
        name, _, wanted = name.rpartition(":")
    if wanted and str(port or "") != wanted:
        return False
    if port and not wanted and not rule.loose:
        return False  # On one computer, every port is another program.
    if fnmatchcase(host, name):
        return True
    return rule.loose and name.startswith("*.") and host == name[2:]


# Taking a command apart ----------------------------------------------------


class Taken:
    """What a shell text holds, as far as it can be told without running it."""

    def __init__(self) -> None:
        # The commands as written, without the words of the shell around them.
        self.simple: List[List[str]] = []
        # Every command that might start: those, and what wrappers such as "env" would run.
        self.tried: List[List[str]] = []
        # False when a part comes from a variable, a pipe or a file, or was not understood.
        self.certain = True
        # False with variables, patterns or redirections, which change what words mean.
        self.plain = True
        # Text that an interpreter or a shell would run as code was seen.
        self.hides = False
        # Where output is redirected to: a file, or a device.
        self.outputs: List[str] = []


def take_apart(command: str) -> Taken:
    """List the commands in a shell text: across ";", pipes, subshells, $(...) and wrappers."""
    taken = Taken()
    found: List[List[str]] = []
    _scan(command, found, taken, 0)
    for words in found:
        while words and words[0] in KEYWORDS:
            words = words[1:]
        if words:
            taken.simple.append(words)
            _unfold(words, taken, 0)
    taken.hides = taken.hides or not taken.certain
    return taken


def _unfold(words: List[str], taken: Taken, depth: int) -> None:
    """Add these words and every command they would start to ``taken.tried``."""
    while words and (words[0] in KEYWORDS or ASSIGNMENT.match(words[0])):
        words = words[1:]
    if not words:
        return
    taken.tried.append(words)
    _inside(words, taken, depth)
    name = _name(words[0]).lower()
    if name in WRAPPERS:
        # Which of its words are options is the wrapper's own business, so each word may
        # be where the command begins.
        more = [Vague("...")] if name in FED else []
        if len(words) > MAX_WORDS:
            taken.certain = False
        for start in range(1, min(len(words), MAX_WORDS)):
            taken.tried.append([*words[start:], *more])
            _inside(words[start:], taken, depth)


def _inside(words: List[str], taken: Taken, depth: int) -> None:
    """Read the commands that a shell, eval, env -S or find would run from its arguments."""
    name = _name(words[0]).lower()
    if INTERPRETERS.fullmatch(name) and (
        "awk" in name or any(word in INLINE_CODE for word in words[1:])
    ):
        taken.hides = True
    script: Optional[str] = None
    if name in SHELLS:
        for index, word in enumerate(words[1:], start=1):
            if word.startswith("-") and not word.startswith("--") and "c" in word:
                script = next(
                    (item for item in words[index + 1 :] if not item.startswith(("-", "+"))), None
                )
                break
        if script is None:
            if any(not word.startswith(("-", "+")) for word in words[1:]):
                return  # A script file: what it runs is as hidden as with "make".
            taken.certain = False  # Its commands come from standard input.
            return
    elif name == "eval":
        script = " ".join(words[1:])
        if any(isinstance(word, Vague) for word in words[1:]):
            script = Vague(script)
    elif name == "env":
        for index, word in enumerate(words[1:], start=1):
            if word in {"-S", "--split-string"} and index + 1 < len(words):
                script = words[index + 1]
            elif word.startswith(("-S", "--split-string=")) and len(word) > 2:
                script = word.partition("=")[2] if word.startswith("--") else word[2:]
    elif name == "find":
        for index, word in enumerate(words):
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
                rest = words[index + 1 :]
                end = next((i for i, item in enumerate(rest) if item in {";", "+"}), len(rest))
                if rest[:end]:
                    _unfold(rest[:end], taken, depth + 1)
    if script is None:
        return
    if isinstance(script, Vague) or depth >= MAX_DEPTH:
        taken.certain = False
        return
    found: List[List[str]] = []
    _scan(script, found, taken, depth + 1)
    for inner in found:
        _unfold(inner, taken, depth + 1)


def _scan(text: str, found: List[List[str]], taken: Taken, depth: int) -> None:
    """Split a shell text into simple commands, each a list of words without their quotes."""
    if depth > MAX_DEPTH:
        taken.certain = False
        return
    words: List[str] = []
    word: Optional[List[str]] = None
    vague = redirected = False
    index, size = 0, len(text)

    def end_word() -> None:
        nonlocal word, vague, redirected
        if word is not None:
            whole = "".join(word)
            if redirected:  # Where output goes is no word of the command.
                redirected = False
                taken.outputs.append(whole)
            elif vague and whole not in TEST_WORDS:
                words.append(Vague(whole))
                taken.plain = False
            else:
                words.append(whole)
        word, vague = None, False

    def end_command() -> None:
        nonlocal words, redirected
        end_word()
        if words:
            found.append(words)
        words, redirected = [], False

    while index < size:
        char = text[index]
        if char == "\\":
            if index + 1 < size and text[index + 1] != "\n":
                word = [*(word or []), text[index + 1]]
            index += 2
        elif char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                taken.certain, end = False, size
            word = [*(word or []), text[index + 1 : end]]
            index = end + 1
        elif char == '"':
            word = list(word or [])
            index += 1
            while index < size and text[index] != '"':
                if text[index] == "\\" and text[index + 1 : index + 2] in {"$", "`", '"', "\\"}:
                    word.append(text[index + 1])
                    index += 2
                elif text[index] in "$`":
                    index, piece, unknown = _substitution(text, index, found, taken, depth)
                    word.append(piece)
                    vague = vague or unknown
                else:
                    word.append(text[index])
                    index += 1
            if index >= size:
                taken.certain = False
            index += 1
        elif char in "$`":
            index, piece, unknown = _substitution(text, index, found, taken, depth)
            word = [*(word or []), piece]
            vague = vague or unknown
        elif char == "#" and word is None:
            end = text.find("\n", index)
            index = size if end < 0 else end
        elif char in " \t\r":
            end_word()
            index += 1
        elif char in ";&|\n()":
            end_command()
            index += 1
        elif char in "<>":
            end_word()
            taken.plain = False
            if text.startswith("<<", index) and not text.startswith("<<<", index):
                taken.certain = False  # A here document may be a script for a shell.
            if text[index + 1 : index + 2] == "(":
                index += 1  # <(...) runs a command; the bracket starts it.
                continue
            while index < size and text[index] in "<>&|":
                index += 1
            redirected = True
        elif char in "{}" and word is None and text[index + 1 : index + 2] in {"", *" \t\n;"}:
            end_command()  # Brackets around a group of commands.
            index += 1
        elif char in "*?[~{}":
            word = [*(word or []), char]
            vague = True
            index += 1
        else:
            word = [*(word or []), char]
            index += 1
    end_command()


def _substitution(
    text: str, index: int, found: List[List[str]], taken: Taken, depth: int
) -> Tuple[int, str, bool]:
    """Read what begins with "$" or a backtick: where it ends, its text, whether it varies.

    Commands inside it are added to ``found``.
    """
    size = len(text)
    following = text[index + 1 : index + 2]
    if text[index] == "`":
        end = index + 1
        while end < size and text[end] != "`":
            end += 2 if text[end] == "\\" else 1
        _scan(text[index + 1 : end].replace("\\`", "`"), found, taken, depth + 1)
    elif following == "(":
        end = _closing(text, index + 1, "(", ")")
        _scan(text[index + 2 : end], found, taken, depth + 1)
    elif following == "{":
        end = _closing(text, index + 1, "{", "}")
        if "$(" in text[index + 2 : end] or "`" in text[index + 2 : end]:
            taken.certain = False
            _scan(text[index + 2 : end], found, taken, depth + 1)
    elif following == "'":  # $'...' with escapes such as \x67, which are not decoded here.
        end = index + 2
        while end < size and text[end] != "'":
            end += 2 if text[end] == "\\" else 1
    else:
        match = VARIABLE.match(text, index + 1)
        if match is None:
            return index + 1, "$", False
        return match.end(), text[index : match.end()], True
    if end >= size:
        taken.certain = False
    return min(end + 1, size), text[index : end + 1], True


def _closing(text: str, start: int, opener: str, closer: str) -> int:
    """Return where the bracket opened at ``start`` closes, skipping what is quoted."""
    depth, index, size = 0, start, len(text)
    while index < size:
        char = text[index]
        if char == "\\":
            index += 1
        elif char == "'":
            end = text.find("'", index + 1)
            index = size if end < 0 else end
        elif char == '"':
            index += 1
            while index < size and text[index] != '"':
                index += 2 if text[index] == "\\" else 1
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return size


def _company_texts() -> set:
    """The deny and ask rules that the company layers added; read the same way as the settings."""
    from anka.company import (
        rules as company_rules,
    )  # Imported here: company rules read the settings.

    layers, _notes = company_rules.layers_for_run()
    return {
        " ".join(str(text).split())
        for layer in layers
        for level in ("deny", "ask")
        for text in getattr(layer.rules, level)
    }


def policy_from(config: Any) -> Policy:
    """Build the rules from loaded settings; the project's part can only forbid and ask."""
    own, theirs = config.permissions, config.project_permissions
    company = _company_texts()
    try:
        rules = [
            parse_rule(
                text,
                level,
                COMPANY if source == USER and " ".join(str(text).split()) in company else source,
            )
            for source, lists in ((USER, own), (PROJECT, theirs))
            for level in LEVELS
            for text in getattr(lists, level, ())
        ]
        # Folders that are never written to: edits are refused, and commands get them read only.
        locked = list(getattr(config, "never_write", ()) or ())
        rules += [parse_rule(f"edit:{text}", "deny", USER) for text in locked]
    except ValueError as exc:
        raise ConfigError(f"The settings are not valid. {exc}") from exc
    return Policy(rules, ignored=theirs.ignored, locked=locked)
