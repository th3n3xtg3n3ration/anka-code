# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Find the text a model wants to replace, and change nothing else.

Models copy imperfectly. Whatever has one possible meaning is put right here, since
every refused edit costs another request; everything else is refused with the lines
that the next try needs.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from anka.conversation.tools import ToolError

MAX_CHAIN_STEPS = 50_000
MAX_SHOWN_LINES = 40
MAX_SHOWN_CHARS = 200
LINE_END = re.compile(r"\r\n|\r|\n")
# As read_file writes it.
NUMBERED = re.compile(r"(\d+): ?")
HALF_NUMBER = re.compile(r"^\d[\d ]*:", re.MULTILINE)  # "1 1: }", a number written badly
Span = Tuple[int, int, str]
Edit = Tuple[str, str, bool, Optional[int]]  # old, new, replace_all, line
Shift = Optional[Callable[[str], Optional[str]]]


# A new text this short is too common to show that a change was made.
ALREADY_MIN_CHARS = 20
MAX_CHOICES = 10


class AlreadyThere(Exception):
    """The new text is in the file and the old one is not: the change was made before."""


def edited(
    raw: str, old: str, new: str, replace_all: bool = False, line: Optional[int] = None
) -> str:
    """Return the file with ``old`` replaced; the line ends around it stay as they are.

    ``line`` counts only when ``old`` is in the file more than once.
    """
    text = LINE_END.sub("\n", raw)
    return _put_in(raw, text, _located(text, old, new, replace_all, line))


def edited_all(raw: str, edits: Sequence[Edit]) -> Tuple[str, List[str]]:
    """Every edit of one file, or none: each is found in the file as it was, none may overlap.

    Return the file and one line per edit that was already made; raise ToolError with one
    line per edit that failed.
    """
    text = LINE_END.sub("\n", raw)
    found: List[Tuple[int, Span]] = []
    failed: List[str] = []
    already: List[str] = []
    for number, (old, new, replace_all, line) in enumerate(edits, start=1):
        if not old:
            failed.append(f"edit {number}: old_text is empty")
            continue
        try:
            found += [(number, span) for span in _located(text, old, new, replace_all, line)]
        except AlreadyThere as exc:
            already.append(f"edit {number}: {exc}")
        except ToolError as exc:
            failed.append(f"edit {number}: {str(exc).splitlines()[0]}")
    found.sort(key=lambda item: item[1][0])
    for (before, first), (after, second) in zip(found, found[1:]):
        if second[0] < first[1]:
            failed.append(f"edit {after} overlaps edit {before}")
    if failed:
        raise ToolError("nothing was changed; these edits failed:\n" + "\n".join(failed))
    if not found:
        raise AlreadyThere("\n".join(already))
    return _put_in(raw, text, [span for _number, span in found]), already


def _located(
    text: str, old: str, new: str, replace_all: bool, line: Optional[int] = None
) -> List[Span]:
    """The places where ``old`` becomes ``new``; ToolError when there are none."""
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    if old == new:
        raise ToolError("old_text and new_text are the same")
    spans = _find(text, old, new, replace_all, line)
    if spans is None:  # Only now: a text may really begin with "80: ".
        plain, plain_new = _without_numbers(old, new)
        if plain != old:
            if plain == plain_new:
                raise ToolError("old_text and new_text are the same")
            old, spans = plain, _find(text, plain, plain_new, replace_all, line)
    if spans is None:
        spans = _forgiven(text, old, new)
    if spans is None:
        _already(text, old, new)
        raise ToolError(_not_found(text.split("\n"), old.strip("\n").split("\n")))
    return spans


def _already(text: str, old: str, new: str) -> None:
    """A distinctive new text that is in the file once, and no close match of old, means it is done.

    A short line such as "return x" stands in many files, so it proves nothing.
    """
    if len(new.strip()) < ALREADY_MIN_CHARS or text.count(new) != 1:
        return
    # The new text is often close to the old one, so it does not count as a place itself. Without
    # this a model that sends a done edit again is told "not found", and sends it for ever.
    at = text.index(new)
    rest = text[:at] + text[at + len(new) :]
    if _likeness(old, rest) >= _likeness(old, new):
        return  # The old text was meant for another place: say so instead.
    first = text.count("\n", 0, text.index(new)) + 1
    last = first + new.count("\n")
    raise AlreadyThere(
        f"Nothing was changed: the new text is already at lines {first}-{last}. "
        "If you meant another place, copy its old text exactly."
    )


def _likeness(old: str, text: str) -> float:
    """How close the longest line of ``old`` comes to a line of ``text``, from 0 to 1."""
    anchor = max((line.strip() for line in old.split("\n")), key=len)
    lines = {line.strip() for line in text.split("\n")}
    return max(difflib.SequenceMatcher(None, anchor, line).ratio() for line in lines)


def _find(
    text: str, old: str, new: str, replace_all: bool, line: Optional[int] = None
) -> Optional[List[Span]]:
    """Locate ``old``, forgiving only differences in trailing or leading whitespace."""
    if replace_all and old in text:
        return [(*match.span(), new) for match in re.finditer(re.escape(old), text)]
    # Places may overlap: "}\n}" is twice in "}\n}\n}".
    places = [match.start() for match in re.finditer(f"(?={re.escape(old)})", text)]
    if len(places) > 1 and line:
        first = [text.count("\n", 0, at) + 1 for at in places]
        size = old.rstrip("\n").count("\n")
        on_line = [at for at, begin in zip(places, first) if begin <= line <= begin + size]
        places = on_line if len(on_line) == 1 else places
    if len(places) == 1:
        start, end = places[0], places[0] + len(old)
        return [(*((start, end) if new else _whole_lines(text, start, end)), new)]
    if places:
        raise ToolError(_which(text, places))
    lines, wanted = text.split("\n"), old.strip("\n").split("\n")
    size = len(wanted)
    for normalize in (str.rstrip, str.strip):
        target = [normalize(line) for line in wanted]
        if not any(target):
            break
        known = [normalize(line) for line in lines]
        hits = [
            at
            for at in range(len(lines) - size + 1)
            if known[at] == target[0] and known[at : at + size] == target
        ]
        if len(hits) > 1 and line:
            on_line = [at for at in hits if at < line <= at + size]
            hits = on_line if len(on_line) == 1 else hits
        if len(hits) > 1:
            starts = [sum(len(line) + 1 for line in lines[:at]) for at in hits]
            raise ToolError(
                f"apart from whitespace, old_text occurs {len(hits)} times, "
                f"{_at_lines(text, starts)}; set line to the one that is meant"
            )
        if hits:
            at = hits[0]
            actual = lines[at : at + size]
            replacement = _same_edges(old, new).split("\n")
            if normalize is str.strip:
                indented = _indented(replacement, wanted, actual)
                if indented is None:
                    raise ToolError(
                        "the indentation of old_text or new_text does not fit the file; copy it "
                        f"exactly:\n{_shown(lines, at, at + size)}"
                    )
                replacement = indented
            start = sum(len(line) + 1 for line in lines[:at])
            end = start + len("\n".join(actual))
            # Without this, a deleted line would leave an empty one behind.
            end += not new and old.endswith("\n") and end < len(text)
            return [(start, end, "\n".join(replacement))]
    return None


def _whole_lines(text: str, start: int, end: int) -> Tuple[int, int]:
    """The place of a deleted text, with its line when nothing else would be left on that."""
    begin = text.rfind("\n", 0, start) + 1
    stop = text.find("\n", end)
    if stop < 0 or text[begin:start].strip() or text[end:stop].strip() or text[end - 1] == "\n":
        return start, end
    return begin, stop + 1


# Forgiving matches -------------------------------------------------------

# One character for one character, so that positions stay the same.
PLAIN = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u202f": " ",
        "\u3000": " ",
        **{code: " " for code in range(0x2002, 0x200B)},
    }
)


def _forgiven(text: str, old: str, new: str) -> Optional[List[Span]]:
    """Retry a text that was not found, each way only where it has exactly one meaning."""
    for attempt in (_plain_marks, _escapes, _left_out):
        spans = attempt(text, old, new)
        if spans:
            return spans
    return None


def _places(text: str, part: str) -> List[int]:
    # Places may overlap, as in _find.
    return [match.start() for match in re.finditer(f"(?={re.escape(part)})", text)]


def _plain_marks(text: str, old: str, new: str) -> Optional[List[Span]]:
    """Typographic quotes, dashes and unusual spaces read as plain ones."""
    folded, wanted = text.translate(PLAIN), old.translate(PLAIN)
    places = _places(folded, wanted) if wanted else []
    if len(places) != 1:
        return None
    at = places[0]
    return [(at, at + len(old), _kept(text[at : at + len(old)], new))]


def _kept(found: str, new: str) -> str:
    """The replacement, with the file's own characters wherever new_text only repeats them."""
    matcher = difflib.SequenceMatcher(
        None, found.translate(PLAIN), new.translate(PLAIN), autojunk=False
    )
    return "".join(
        found[first:last] if kind == "equal" else new[from_:to]
        for kind, first, last, from_, to in matcher.get_opcodes()
    )


def _escapes(text: str, old: str, new: str) -> Optional[List[Span]]:
    """A literal \\n or \\" that a model wrote where the file has the character itself."""
    plain_old = _unescaped(old)
    places = _places(text, plain_old) if plain_old else []
    if len(places) != 1 or plain_old == _unescaped(new):
        return None
    return [(places[0], places[0] + len(plain_old), _unescaped(new))]


def _unescaped(part: str) -> str:
    return part.replace("\\n", "\n").replace('\\"', '"')


def _left_out(text: str, old: str, new: str) -> Optional[List[Span]]:
    """old_text with "..." lines for lines left out, when new_text keeps those marks.

    What the "..." stood for in the file stays as it is.
    """
    marks = [line for line in old.split("\n") if line.strip() == "..."]
    if not marks or [line for line in new.split("\n") if line.strip() == "..."] != marks:
        return None
    parts = _split_at_marks(old)
    lines = text.split("\n")
    chains = _chains(lines, parts)
    if len(chains) != 1:
        return None
    (first, last, gaps) = chains[0]
    replacement: List[str] = []
    for index, piece in enumerate(_split_at_marks(new)):
        replacement += piece
        if index < len(gaps):
            replacement += gaps[index]
    start = sum(len(line) + 1 for line in lines[:first])
    end = start + len("\n".join(lines[first:last]))
    return [(start, end, "\n".join(replacement))]


def _split_at_marks(part: str) -> List[List[str]]:
    pieces: List[List[str]] = [[]]
    for line in part.split("\n"):
        if line.strip() == "...":
            pieces.append([])
        else:
            pieces[-1].append(line)
    return pieces


def _chains(lines: List[str], parts: List[List[str]]) -> List[Tuple[int, int, List[List[str]]]]:
    """Each place where the parts occur in order, with the lines between them; at most two."""
    if any(not part or not any(line.strip() for line in part) for part in parts):
        return []
    found: List[Tuple[int, int, List[List[str]]]] = []
    budget = [MAX_CHAIN_STEPS]

    def walk(index: int, after: int, first: int, gaps: List[List[str]]) -> None:
        if len(found) > 1 or budget[0] <= 0:
            return
        budget[0] -= 1
        part = parts[index]
        for at in range(after, len(lines) - len(part) + 1):
            if [line.rstrip() for line in lines[at : at + len(part)]] != [
                line.rstrip() for line in part
            ]:
                continue
            begin = at if index == 0 else first
            between = [*gaps, lines[after:at]] if index else gaps
            if index == len(parts) - 1:
                found.append((begin, at + len(part), between))
            else:
                walk(index + 1, at + len(part), begin, between)

    walk(0, 0, 0, [])
    return found if budget[0] > 0 else []


def _which(text: str, places: List[int]) -> str:
    """Ask which place is meant.

    Small models know the line, but cannot copy more lines around it; and told only that
    replace_all exists, they set it and change places that the task did not mean.
    """
    lines = text.split("\n")
    numbers = list(dict.fromkeys(text.count("\n", 0, at) + 1 for at in places))
    problem = f"old_text occurs {len(places)} times, {_at_lines(text, places)}"
    if len(numbers) < len(places):
        return f"{problem}; include more of the text around it, or set replace_all"
    shown = "\n".join(f"{n}: {lines[n - 1][:MAX_SHOWN_CHARS]}" for n in numbers[:MAX_CHOICES])
    return (
        f"{problem}:\n{shown}\nSend the same call again with line set to the number of the one "
        "that the task means, or to 0 if it means every one"
    )


def _at_lines(text: str, places: Sequence[int]) -> str:
    lines = list(dict.fromkeys(text.count("\n", 0, at) + 1 for at in places))
    named = ", ".join(str(line) for line in lines[:10])
    return f"at line{'s' if len(lines) > 1 else ''} {named}{' and more' if len(lines) > 10 else ''}"


def _same_edges(old: str, new: str) -> str:
    """Drop the empty lines around ``new`` that were also around ``old``."""
    head = len(old) - len(old.lstrip("\n"))
    tail = len(old) - len(old.rstrip("\n"))
    while head and new.startswith("\n"):
        head, new = head - 1, new[1:]
    while tail and new.endswith("\n"):
        tail, new = tail - 1, new[:-1]
    return new


def _not_found(lines: List[str], wanted: List[str]) -> str:
    """Say what is wrong, with the lines that a second try can copy."""
    problem = "old_text was not found; copy it exactly from the file."
    # Each line that fits speaks for one place of the whole text.
    index: Dict[str, List[int]] = {}
    for number, line in enumerate(wanted):
        if len(line.strip()) > 3:
            index.setdefault(line.strip(), []).append(number)
    votes = Counter(
        at - number for at, line in enumerate(lines) for number in index.get(line.strip(), [])
    )
    if votes:
        first = max(votes, key=lambda at: (votes[at], -at))
    else:
        anchor = max((line.strip() for line in wanted), key=len, default="")
        stripped = [line.strip() for line in lines]
        near = difflib.get_close_matches(anchor, stripped, n=1, cutoff=0.6)
        if not near:
            return problem
        first = stripped.index(near[0]) - [line.strip() for line in wanted].index(anchor)
    return f"{problem} The closest part is:\n{_shown(lines, first - 2, first + len(wanted) + 2)}"


def _shown(lines: List[str], first: int, end: int) -> str:
    first = max(0, first)
    end = min(len(lines), end)
    shown = [
        f"{number}: {line[:MAX_SHOWN_CHARS]}"
        for number, line in enumerate(lines[first:end][:MAX_SHOWN_LINES], start=first + 1)
    ]
    if end - first > len(shown):
        shown.append(f"[continue with read_file, start={first + len(shown) + 1}]")
    return "\n".join(shown)


def _without_numbers(old: str, new: str) -> Tuple[str, str]:
    """Drop the "12: " prefixes of read_file when a model copied them along."""
    numbers, plain = _numbers(old)
    if numbers[:1] == [None] and _counting(numbers[1:]):
        # The first line was copied from after its number. The same must be true of new_text.
        in_new, plain_new = _numbers(new)
        known = [number for number in in_new if number is not None]
        if not set(known) <= set(numbers) or known != sorted(set(known), key=int):
            return old, new
        return (old, new) if HALF_NUMBER.search(plain_new) else (plain, plain_new)
    if not numbers or None in numbers:
        return old, new
    in_new, plain_new = _numbers(new)
    if not any(number is not None for number in in_new):
        return plain, new
    if None in in_new or in_new[0] != numbers[0]:
        # Some of these may belong to the text.
        raise ToolError("there are line numbers in old_text and new_text; send both without them")
    return plain, plain_new


def _counting(numbers: Sequence[Optional[str]]) -> bool:
    """Whether these are the numbers of lines that follow each other."""
    given = [int(number) for number in numbers if number is not None]
    return bool(given) and given == list(range(given[0], given[0] + len(numbers)))


def _numbers(text: str) -> Tuple[List[Optional[str]], str]:
    """Return the number before each line that is not empty, and the text without them."""
    lines = text.split("\n")
    found = [match[1] if (match := NUMBERED.match(line)) else None for line in lines if line]
    return found, "\n".join(NUMBERED.sub("", line, count=1) for line in lines)


# Indentation ------------------------------------------------------------


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _indented(new: List[str], wanted: List[str], actual: List[str]) -> Optional[List[str]]:
    """Give the replacement the indentation of the file, or None if that is a guess."""
    pairs = [(_indent(w), _indent(a)) for w, a in zip(wanted, actual) if a.strip()]
    first = next((_indent(line) for line in new if line.strip()), None)
    if first == pairs[0][1] != pairs[0][0]:
        return None  # Only old_text seems to be off.
    for shift in (_added(pairs), _removed(pairs), _other_kind(pairs), _by_pairs(pairs)):
        if shift is None:
            continue
        result = []
        for line in new:
            indent = shift(_indent(line)) if line.strip() else ""
            if indent is None:
                return None
            result.append(indent + line.lstrip() if line.strip() else line)
        return result
    return None


def _added(pairs: List[Tuple[str, str]]) -> Shift:
    """All lines lack the same indentation."""
    given, real = pairs[0]
    extra = real[: len(real) - len(given)]
    if all(real == extra + given for given, real in pairs):
        return lambda indent: extra + indent
    return None


def _removed(pairs: List[Tuple[str, str]]) -> Shift:
    """All lines have the same indentation too much."""
    given, real = pairs[0]
    surplus = given[: len(given) - len(real)]
    if all(given == surplus + real for given, real in pairs):
        return lambda indent: indent[len(surplus) :] if indent.startswith(surplus) else None
    return None


def _other_kind(pairs: List[Tuple[str, str]]) -> Shift:
    """Tabs where the file has spaces, or the other way round."""
    to_spaces = _width(pairs)
    if to_spaces:
        return lambda indent: None if indent.strip("\t") else " " * to_spaces * len(indent)
    to_tabs = _width([(real, given) for given, real in pairs])
    if to_tabs:
        return lambda indent: (
            None if indent.strip(" ") or len(indent) % to_tabs else "\t" * (len(indent) // to_tabs)
        )
    return None


def _by_pairs(pairs: List[Tuple[str, str]]) -> Shift:
    """Each indentation of old_text stands for one of the file, whatever the rule behind it."""
    known = dict(pairs)
    if len(known) < 2 or any(known[given] != real for given, real in pairs):
        return None
    return known.get  # One that old_text does not have stays a guess.


def _width(pairs: List[Tuple[str, str]]) -> int:
    """Return how many spaces stand for one tab in all pairs, or 0."""
    tabs, spaces = next((pair for pair in pairs if pair[0]), ("", ""))
    width = len(spaces) // len(tabs) if tabs else 0
    fits = all(not a.strip("\t") and b == " " * width * len(a) for a, b in pairs)
    return width if width > 1 and fits else 0


# Line ends --------------------------------------------------------------


def _put_in(raw: str, text: str, spans: List[Span]) -> str:
    """Replace the spans of ``text``, which is ``raw`` with plain line ends."""
    ends = LINE_END.findall(raw)
    parts: List[str] = []
    at = used = 0
    for start, end, new in spans:
        before, old = text[at:start], text[start:end]
        parts.append(_ended(before, ends[used:]))
        used += before.count("\n")
        own = ends[used : used + old.count("\n")]
        near = ends[min(used, len(ends) - 1)] if ends else "\n"
        parts.append(_ended(new, _line_ends(old, new, own, near)))
        used += len(own)
        at = end
    return "".join([*parts, _ended(text[at:], ends[used:])])


def _ended(text: str, ends: Sequence[str]) -> str:
    """Give each line its own end; there may be more ends than lines."""
    *lines, last = text.split("\n")
    return "".join(line + end for line, end in zip(lines, ends)) + last


def _line_ends(old: str, new: str, own: List[str], near: str) -> List[str]:
    """Choose the line ends of a replacement: kept lines keep theirs."""
    count = new.count("\n")
    if len(set(own) | {near}) == 1:
        return [near] * count
    chosen: List[Optional[str]] = [None] * count
    matcher = difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False)
    for _kind, old_from, old_to, new_from, new_to in matcher.get_opcodes():
        for source, target in zip(range(old_from, old_to), range(new_from, new_to)):
            if source < len(own) and target < count:
                chosen[target] = own[source]
    result: List[str] = []
    for end in chosen:
        result.append(end or (result[-1] if result else near))
    return result
