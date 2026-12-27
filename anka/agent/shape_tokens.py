# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Find and rewrite code of one shape in JavaScript, Go, Java, Rust and C#, by tokens.

Strings, comments and (JavaScript) regular expressions are read as one token, so a pattern never
matches inside them. A metavariable "$name" in the pattern takes a balanced run of tokens that has
no top-level comma or semicolon. Where a file cannot be read with certainty, the tokenizer refuses
it (Uncertain) and the file is left out and named; nothing is guessed.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

LANGUAGES = {
    "javascript": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"),
    "go": (".go",),
    "java": (".java",),
    "rust": (".rs",),
    "csharp": (".cs",),
}
META = re.compile(r"^\$[A-Za-z_]\w*$")
RUST_RAW = re.compile(r"b?r(#*)\"")
REGEX_AFTER_WORD = {
    "return",
    "typeof",
    "case",
    "in",
    "of",
    "void",
    "delete",
    "throw",
    "yield",
    "await",
}
OPEN, CLOSE = "([{", ")]}"


class Uncertain(ValueError):
    """The file cannot be read with certainty; it is left out."""


@dataclass(frozen=True)
class Token:
    kind: str  # "id", "num", "str", or "op"
    text: str
    start: int
    end: int


def language_of(path: str) -> Optional[str]:
    for language, extensions in LANGUAGES.items():
        if path.endswith(extensions):
            return language
    return None


def _ident(char: str) -> bool:
    return char.isalnum() or char in "_$"


def tokenize(source: str, language: str) -> List[Token]:
    if language not in LANGUAGES:
        raise ValueError(f"no token rules for {language}")
    tokens: List[Token] = []
    stack: List[Tuple[str, int]] = []
    i, n = 0, len(source)
    while i < n:
        c = source[i]
        if c in " \t\r\n\f\v":
            i += 1
            continue
        if source.startswith("//", i):
            end = source.find("\n", i)
            i = n if end < 0 else end
            continue
        if source.startswith("/*", i):
            i = _block_comment_end(source, i, language)
            continue
        if (
            language == "rust"
            and (c in "rb")
            and RUST_RAW.match(source, i)
            and not _ident_before(source, i)
        ):
            end = _rust_raw_end(source, i)
            tokens.append(Token("str", source[i:end], i, end))
            i = end
            continue
        if c == "@" and language == "csharp" and source.startswith('@"', i):
            if i > 0 and source[i - 1] == "$":
                raise Uncertain("an interpolated string is not read with certainty")
            end = _verbatim_end(source, i + 1)
            tokens.append(Token("str", source[i:end], i, end))
            i = end
            continue
        if c == '"':
            if language == "csharp" and i > 0 and source[i - 1] == "$":
                raise Uncertain("an interpolated string is not read with certainty")
            if language in ("java", "csharp") and source.startswith('"""', i):
                raise Uncertain("a text block is not read with certainty")
            end = _quoted_end(source, i, '"', escapes=True)
            tokens.append(Token("str", source[i:end], i, end))
            i = end
            continue
        if c == "'":
            if language == "rust" and not _rust_char(source, i):
                tokens.append(Token("op", "'", i, i + 1))  # A lifetime: 'a
                i += 1
                continue
            end = _quoted_end(source, i, "'", escapes=True)
            tokens.append(Token("str", source[i:end], i, end))
            i = end
            continue
        if c == "`" and language == "javascript":
            end = _template_end(source, i)
            tokens.append(Token("str", source[i:end], i, end))
            i = end
            continue
        if c == "`" and language == "go":
            end = source.find("`", i + 1)
            if end < 0:
                raise Uncertain("an unclosed raw string")
            tokens.append(Token("str", source[i : end + 1], i, end + 1))
            i = end + 1
            continue
        if c == "/" and language == "javascript":
            if _regex_here(tokens):
                end = _regex_end(source, i)
                tokens.append(Token("str", source[i:end], i, end))
                i = end
                continue
        if _ident(c) and not c.isdigit():
            j = i
            while j < n and _ident(source[j]):
                j += 1
            tokens.append(Token("id", source[i:j], i, j))
            i = j
            continue
        if c.isdigit():
            j = i
            while j < n and (_ident(source[j]) or source[j] == "."):
                j += 1
            tokens.append(Token("num", source[i:j], i, j))
            i = j
            continue
        if c in OPEN:
            stack.append((c, i))
        elif c in CLOSE:
            if not stack or OPEN[CLOSE.index(c)] != stack[-1][0]:
                raise Uncertain("the brackets do not balance")
            stack.pop()
        tokens.append(Token("op", c, i, i + 1))
        i += 1
    if stack:
        raise Uncertain("the brackets do not balance")
    return tokens


def _ident_before(source: str, i: int) -> bool:
    return i > 0 and _ident(source[i - 1])


def _block_comment_end(source: str, i: int, language: str) -> int:
    depth, j = 0, i
    while True:
        open_at, close_at = source.find("/*", j), source.find("*/", j)
        if close_at < 0:
            raise Uncertain("an unclosed comment")
        if language == "rust" and 0 <= open_at < close_at:
            depth += 1
            j = open_at + 2
            continue
        depth -= 1
        j = close_at + 2
        if depth <= 0:
            return j


def _quoted_end(source: str, i: int, quote: str, escapes: bool) -> int:
    j = i + 1
    while j < len(source):
        char = source[j]
        if char == "\n":
            raise Uncertain("a string runs over a line end")
        if escapes and char == "\\":
            j += 2
            continue
        if char == quote:
            return j + 1
        j += 1
    raise Uncertain("an unclosed string")


def _verbatim_end(source: str, quote_at: int) -> int:
    j = quote_at + 1
    while j < len(source):
        if source[j] == '"':
            if j + 1 < len(source) and source[j + 1] == '"':
                j += 2
                continue
            return j + 1
        j += 1
    raise Uncertain("an unclosed verbatim string")


def _template_end(source: str, i: int) -> int:
    j = i + 1
    while j < len(source):
        if source[j] == "\\":
            j += 2
            continue
        if source.startswith("${", j):
            raise Uncertain("a template with an expression is not read with certainty")
        if source[j] == "`":
            return j + 1
        j += 1
    raise Uncertain("an unclosed template string")


def _rust_raw_end(source: str, i: int) -> int:
    match = RUST_RAW.match(source, i)
    closing = '"' + match.group(1)
    end = source.find(closing, match.end())
    if end < 0:
        raise Uncertain("an unclosed raw string")
    return end + len(closing)


def _rust_char(source: str, i: int) -> bool:
    """Whether a quote opens a character literal, not a lifetime."""
    if i + 1 < len(source) and source[i + 1] == "\\":
        return True
    return i + 2 < len(source) and source[i + 2] == "'"


def _regex_here(tokens: Sequence[Token]) -> bool:
    if not tokens:
        return True
    last = tokens[-1]
    if last.kind == "op" and last.text == "}":
        raise Uncertain("a slash after a brace is not read with certainty")
    if last.kind == "op":
        return last.text not in ")]"
    if last.kind == "id":
        return last.text in REGEX_AFTER_WORD
    return False


def _regex_end(source: str, i: int) -> int:
    j, in_class = i + 1, False
    while j < len(source) and source[j] != "\n":
        char = source[j]
        if char == "\\":
            j += 2
            continue
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            j += 1
            while j < len(source) and _ident(source[j]):
                j += 1
            return j
        j += 1
    raise Uncertain("a regular expression is not read with certainty")


def _is_meta(token: Token) -> bool:
    return token.kind == "id" and bool(META.match(token.text))


def check(pattern: str, template: str, language: str) -> None:
    """Refuse a pattern or template that cannot be used as a rule."""
    pattern_tokens = tokenize(pattern, language)
    if not pattern_tokens:
        raise ValueError("pattern is empty")
    literal = [t for t in pattern_tokens if not _is_meta(t)]
    if not literal:
        raise ValueError(
            "the pattern must have code besides the names $x; otherwise it matches everything"
        )
    for first, second in zip(pattern_tokens, pattern_tokens[1:]):
        if _is_meta(first) and _is_meta(second):
            raise ValueError("two names in a row cannot be told apart; put code between them")
    names = {t.text for t in pattern_tokens if _is_meta(t)}
    if template.strip():
        for used in re.findall(r"\$[A-Za-z_]\w*", template):
            if used not in names:
                raise ValueError(f"{used} in the rewrite is not a name of the pattern")
        tokenize(template, language)


def _scan(tokens: Sequence[Token], start: int, stop: Optional[Token]) -> int:
    """The end of a balanced run from start that stops at a top-level stop, comma, or semicolon."""
    depth, k = 0, start
    while k < len(tokens):
        token = tokens[k]
        if depth == 0 and stop is not None and token.kind == stop.kind and token.text == stop.text:
            break
        if token.kind == "op" and token.text in OPEN:
            depth += 1
        elif token.kind == "op" and token.text in CLOSE:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and token.kind == "op" and token.text in (",", ";"):
            break
        k += 1
    return k if depth == 0 else start


def _match(
    tokens: Sequence[Token], at: int, pattern: Sequence[Token]
) -> Optional[Tuple[int, Dict[str, Tuple[int, int]]]]:
    binds: Dict[str, Tuple[int, int]] = {}
    j = at
    for p, item in enumerate(pattern):
        if _is_meta(item):
            stop = pattern[p + 1] if p + 1 < len(pattern) else None
            end = _scan(tokens, j, stop)
            if end == j:
                return None
            span = (j, end)
            if item.text in binds:
                first, again = binds[item.text], span
                if [t.text for t in tokens[first[0] : first[1]]] != [
                    t.text for t in tokens[again[0] : again[1]]
                ]:
                    return None
            else:
                binds[item.text] = span
            j = end
        else:
            if j >= len(tokens) or tokens[j].kind != item.kind or tokens[j].text != item.text:
                return None
            j += 1
    return j, binds


def find(
    source: str, pattern: str, language: str
) -> List[Tuple[int, int, Dict[str, Tuple[int, int]], List[Token]]]:
    """Non-overlapping matches, left to right, as token index spans and bindings."""
    tokens = tokenize(source, language)
    pattern_tokens = tokenize(pattern, language)
    found = []
    i = 0
    while i < len(tokens):
        hit = _match(tokens, i, pattern_tokens)
        if hit is None or hit[0] == i:
            i += 1
            continue
        found.append((i, hit[0], hit[1], tokens))
        i = hit[0]
    return found


def rewrite(source: str, pattern: str, template: str, language: str) -> Tuple[str, int]:
    """The source with each match replaced by the template; the result must read as code again."""
    check(pattern, template, language)
    hits = find(source, pattern, language)
    if not hits:
        return source, 0
    out: List[str] = []
    cursor = 0
    for first, last, binds, tokens in hits:
        start, end = tokens[first].start, tokens[last - 1].end
        filled = template
        for name, (a, b) in binds.items():
            text = source[tokens[a].start : tokens[b - 1].end] if b > a else ""
            filled = re.sub(re.escape(name) + r"(?!\w)", lambda _m, value=text: value, filled)
        out.append(source[cursor:start])
        out.append(filled)
        cursor = end
    out.append(source[cursor:])
    result = "".join(out)
    try:
        tokenize(result, language)
    except Uncertain as exc:
        raise ValueError("the rewrite gives code that does not read as code") from exc
    return result, len(hits)
