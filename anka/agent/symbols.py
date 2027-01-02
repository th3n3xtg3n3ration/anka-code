# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Where things are defined and used, so that finding out does not mean reading files."""

from __future__ import annotations

import ast
import functools
import hashlib
import json
import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Pattern, Sequence, Set, Tuple

from anka.agent.turkish_words import english_words, fold, turkish_only
from anka.execution.changes import is_test_file
from anka.workspace import atomic_write, config_root

logger = logging.getLogger(__name__)

MAX_FILES = 20_000
MAX_FILE_BYTES = 500_000
MAX_USES = 60
MAX_LISTED = 120
HINT_LINES = 12
HINT_CHARS = 1_200
# The ranked map at the start of a conversation: about a thousand tokens.
MAP_CHARS = 4_000
MAP_SYMBOLS = 6  # Definitions shown for one file.
MAP_OWNERS = 5  # A name defined in more files than this says nothing about any of them.
WORD = re.compile(r"[A-Za-z_$][\w$]*")
# Words of a request, in any script, that a name can match.
WORDS = re.compile(r"[^\W\d_]\w*")
# What was read of a project's code is kept between runs, so that a new conversation does not
# read every file again. Only files whose time and size are the same are taken from it.
KEPT_VERSION = 1
MAX_KEPT_BYTES = 64_000_000
# Finding code by what it does: the definitions shown, and how many new ones a model is
# asked to read in one search (the rest are read in later searches).
ABOUT_LINES = 15
ABOUT_NEW_VECTORS = 3_000
ABOUT_BATCH = 128
NAME_PARTS = re.compile(r"_|(?<=[a-z])(?=[A-Z])")
# Words that name nothing in particular, in English and Turkish.
COMMON_WORDS = frozenset(
    """a about after all also and any are as at be before but by can change could do does
    during each else for from get give how i if in into is it its just let make me my no not of
    on only or please same so some still such than that the then there these this to use want
    we what when where which who why will with would you your add fix run update file files code
    bug error problem thing things need should more most one new old
    bir bu şu ve ile için da de ki mi mı mu mü ne neden nasıl gibi daha çok en var yok olan
    olarak sonra önce dosya kod kodu hata sorun şey lütfen ama veya hem tüm her yap düzelt
    ekle değiştir güncelle kullan çalıştır bunu şunu""".split()
)
MODIFIERS = (
    r"(?:(?:export|default|declare|public|private|protected|internal|static|final|abstract|sealed"
    r"|override|virtual|open|data|suspend|inline|async|unsafe|partial|readonly|fileprivate"
    r"|mutating|const|extern|pub(?:\([^)]*\))?)\s+)*"
)


def _patterns(*sources: str) -> List[Pattern[str]]:
    return [re.compile(rf"^(\s*){MODIFIERS}{source}") for source in sources]


SCRIPT = _patterns(
    r"(?:class|interface|enum|namespace|function\*?)\s+(?P<name>[\w$]+)",
    r"type\s+(?P<name>[\w$]+)\s*(?:<[^=]*>)?\s*=",
    r"(?:const|let|var)?\s*(?P<name>[\w$]+)\s*(?::[^=]+)?=\s*(?:async\s*)?"
    r"(?:function\b|\([^)]*\)\s*(?::[^=]+)?=>|[\w$]+\s*=>)",
    r"(?:get\s+|set\s+)?(?P<name>[\w$]+)\s*(?:<[^>]*>)?\([^;]*\)\s*(?::[^{]+)?\{\s*$",
)
JAVA = _patterns(
    r"(?:class|interface|enum|record|struct|object|@interface|trait)\s+(?P<name>\w+)",
    r"(?:fun|def)\s+(?:<[^>]*>\s*)?(?:\w+\.)?(?P<name>\w+)\s*[(\[<]",
    r"(?:<[^>]*>\s*)?[\w.]+(?:<[^()]*>)?(?:\[\])*\??\s+(?P<name>\w+)\s*\([^;]*(?:\{|=>|,)\s*.*$",
)
LANGUAGES: Dict[str, List[Pattern[str]]] = {
    **dict.fromkeys((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"), SCRIPT),
    **dict.fromkeys((".java", ".kt", ".kts", ".cs", ".scala"), JAVA),
    ".go": _patterns(
        r"func\s+(?:\([^)]*\)\s*)?(?P<name>\w+)\s*[(\[]", r"type\s+(?P<name>\w+)\s+\S"
    ),
    ".rs": _patterns(
        r"(?:fn|struct|enum|trait|union|mod|type)\s+(?P<name>\w+)",
        r"impl(?:<[^>]*>)?\s+(?:.*\bfor\s+)?(?P<name>\w+)",
        r"macro_rules!\s+(?P<name>\w+)",
    ),
    ".rb": _patterns(r"(?:def|class|module)\s+(?:self\.)?(?P<name>[\w:]+[?!]?)"),
    ".php": _patterns(r"(?:function|class|interface|trait|enum)\s+&?(?P<name>\w+)"),
    ".swift": _patterns(
        r"(?:func|class|struct|enum|protocol|actor|extension|typealias)\s+(?P<name>\w+)"
    ),
    **dict.fromkeys(
        (".c", ".h", ".cc", ".cpp", ".hpp", ".m"),
        _patterns(
            r"(?:typedef\s+)?(?:class|struct|enum|union|namespace)\s+(?P<name>\w+)[^;]*$",
            r"[\w:]+(?:<[^()]*>)?[\s*&]+(?:\w+::)?(?P<name>\w+)\s*\([^;]*$",
            r"#define\s+(?P<name>\w+)",
        ),
    ),
}
# Read like a definition by the loose patterns above, but none.
KEYWORDS = frozenset(
    "if else for while switch catch return new throw await do try with function case using lock "
    "when match sizeof typeof delete yield synchronized constructor".split()
)
CODE = frozenset({".py", *LANGUAGES})


@dataclass(frozen=True)
class Symbol:
    name: str
    line: int
    # The last line that belongs to it, or where the next one starts.
    end: int
    signature: str
    depth: int


@dataclass(frozen=True)
class _File:
    stamp: Tuple[int, int]
    symbols: List[Symbol]
    words: FrozenSet[str]


def kept_path(root: Path) -> Path:
    """Where the code map of a project is kept: one file for each folder, named by its path."""
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:32]
    return config_root() / "code_maps" / f"{digest}.json"


def _read_kept(path: Path) -> Tuple[Dict[str, _File], Dict[str, Any]]:
    """The kept files of a code map and its last ranking; what is not as written here is left out."""
    try:
        if path.stat().st_size > MAX_KEPT_BYTES:
            return {}, {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(data, dict) or data.get("version") != KEPT_VERSION:
        return {}, {}
    found: Dict[str, _File] = {}
    for relative, entry in (data.get("files") or {}).items():
        try:
            stamp = (int(entry["stamp"][0]), int(entry["stamp"][1]))
            symbols = [
                Symbol(str(name), int(line), int(end), str(signature), int(depth))
                for name, line, end, signature, depth in entry["symbols"]
            ]
            words = frozenset(str(word) for word in entry["words"])
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            continue
        found[str(relative)] = _File(stamp, symbols, words)
    ranked = data.get("ranked")
    try:
        ranked = {
            "key": str(ranked["key"]),
            "lines": [str(line) for line in ranked["lines"]],
            "importance": {str(k): float(v) for k, v in ranked["importance"].items()},
        }
    except (KeyError, TypeError, ValueError, AttributeError):
        ranked = {}
    return found, ranked


class CodeMap:
    """Know the symbols of a project; files are read again only after they changed."""

    def __init__(self, root_path: Path, keep: bool = False) -> None:
        self.root_path = root_path
        self._files: Dict[str, _File] = {}
        self._keep = keep
        self._read_kept = not keep  # Read once, at the first look.
        self._changed = False
        # How much the rest of the code leans on each file, once ranked() has run.
        self.importance: Dict[str, float] = {}
        # The last ranking and the files it was made from: unchanged files rank the same.
        self._ranked: Dict[str, Any] = {}

    def _load(self, files: Sequence[str]) -> Dict[str, _File]:
        if not self._read_kept:
            self._read_kept = True
            kept, ranked = _read_kept(kept_path(self.root_path))
            self._files = {**kept, **self._files}
            self._ranked = self._ranked or ranked
        known = {}
        for relative in files:
            if PurePosixPath(relative).suffix not in CODE or len(known) >= MAX_FILES:
                continue
            path = self.root_path / relative
            try:
                info = path.lstat()
                stamp = (info.st_mtime_ns, info.st_size)
                item = self._files.get(relative)
                if item is None or item.stamp != stamp:
                    if path.is_symlink() or info.st_size > MAX_FILE_BYTES:
                        continue
                    text = path.read_text(encoding="utf-8", errors="replace")
                    words = frozenset(WORD.findall(text))
                    item = _File(stamp, symbols_of(relative, text), words)
                    self._changed = True
            except OSError:
                continue
            known[relative] = item
        self._changed = self._changed or len(known) != len(self._files)
        self._files = known
        return known

    def save(self) -> None:
        """Keep what was read for the next run, when anything was read since the last time."""
        if not self._keep or not self._changed:
            return
        self._changed = False
        files = {
            relative: {
                "stamp": list(item.stamp),
                "symbols": [
                    [one.name, one.line, one.end, one.signature, one.depth] for one in item.symbols
                ],
                "words": sorted(item.words),
            }
            for relative, item in self._files.items()
        }
        kept = {"version": KEPT_VERSION, "files": files, "ranked": self._ranked}
        data = json.dumps(kept, separators=(",", ":"))
        if len(data) > MAX_KEPT_BYTES:
            return
        target = kept_path(self.root_path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(target, data.encode("utf-8"))
        except OSError:
            logger.debug("The code map of %s was not kept", self.root_path, exc_info=True)

    def holding(self, name: str, files: Sequence[str]) -> List[str]:
        """Return the files in which a name occurs."""
        return [relative for relative, item in self._load(files).items() if name in item.words]

    def find(self, name: str, files: Sequence[str]) -> Tuple[List[str], List[str]]:
        """Return where a name is defined, and where else it appears."""
        wanted = re.split(r"\.|::|#|->", name.strip().rstrip("()"))[-1]
        known = self._load(files)
        defined, uses, places = [], [], set()
        for relative, item in known.items():
            for symbol in item.symbols:
                if symbol.name == wanted:
                    places.add((relative, symbol.line))
                    until = f"-{symbol.end}" if symbol.end > symbol.line else ""
                    defined.append(f"{relative}:{symbol.line}{until}: {symbol.signature}")
        word = re.compile(rf"(?<![\w$]){re.escape(wanted)}(?![\w$])")
        # Real code first; tests come last.
        for relative in sorted(known, key=lambda path: (is_test_file(path), path)):
            if wanted not in known[relative].words:
                continue
            try:
                text = (self.root_path / relative).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if (relative, number) not in places and word.search(line):
                    inside = _around(known[relative].symbols, number)
                    where = f" (in {inside})" if inside else ""
                    uses.append(f"{relative}:{number}{where}: {line.strip()[:160]}")
        return defined, uses

    def similar(self, name: str) -> List[str]:
        """Return known names that contain this one."""
        part = name.casefold()
        names = {symbol.name for item in self._files.values() for symbol in item.symbols}
        return sorted((item for item in names if part in item.casefold()), key=len)[:10]

    def outline(self, relative: str) -> List[str]:
        """Return what one file defines."""
        item = self._load([*self._files, relative]).get(relative)
        return [
            f"{symbol.line}: {'  ' * symbol.depth}{symbol.signature}"
            for symbol in (item.symbols if item else [])
        ]

    def overview(self, folder: str, files: Sequence[str]) -> List[str]:
        """Return the definitions of a folder that most other files refer to."""
        known = self._load(files)
        counts = Counter(word for item in known.values() for word in item.words)
        prefix = f"{folder.strip('/')}/" if folder.strip("/.") else ""
        ranked = [
            (counts[symbol.name] - 1, relative, symbol)
            for relative, item in known.items()
            if relative.startswith(prefix) and not is_test_file(relative)
            for symbol in item.symbols
            if not symbol.name.startswith("_") and symbol.depth == 0
        ]
        # A name defined in many places says little about any one of them.
        twins = Counter(symbol.name for _count, _relative, symbol in ranked)
        ranked.sort(key=lambda entry: (-entry[0] / twins[entry[2].name], entry[1], entry[2].line))
        chosen = sorted(ranked[:MAX_LISTED], key=lambda entry: (entry[1], entry[2].line))
        lines, last = [], ""
        for count, relative, symbol in chosen:
            if relative != last:
                lines.append(relative)
                last = relative
            used = f"  [{count} files]" if count > 0 else ""
            lines.append(f"  {symbol.line}: {symbol.signature}{used}")
        return lines

    def ranked(self, files: Sequence[str], budget: int = MAP_CHARS) -> List[str]:
        """The files that the rest of the code leans on most, each with its main definitions.

        As in a repository map: a file that uses a name defined in another file points to it, and
        the points are ranked like links between pages (PageRank), so a file many important files
        use comes first. Tests count as users but are not listed. The lines stop at the budget.
        """
        known = self._load(files)
        key = hashlib.sha256(
            json.dumps([budget, sorted((rel, item.stamp) for rel, item in known.items())]).encode()
        ).hexdigest()
        if self._ranked.get("key") == key:
            self.importance = dict(self._ranked["importance"])
            return list(self._ranked["lines"])
        lines = self._rank(known, budget)
        self._ranked = {"key": key, "lines": lines, "importance": dict(self.importance)}
        self._changed = True  # The ranking is kept with the files.
        return lines

    def _rank(self, known: Dict[str, _File], budget: int) -> List[str]:
        self.importance = {}
        owners: Dict[str, Set[str]] = defaultdict(set)
        for relative, item in known.items():
            if is_test_file(relative):
                continue
            for symbol in item.symbols:
                if symbol.depth == 0 and len(symbol.name) >= 3 and not symbol.name.startswith("_"):
                    owners[symbol.name].add(relative)
        names = {name for name, where in owners.items() if len(where) <= MAP_OWNERS}
        # A plain word in most files of a language is the language's (or the package's), not a use;
        # a name in parts, like read_settings, in most files is the code everything leans on.
        sizes = Counter(_family(relative) for relative in known)
        users = Counter(
            (name, _family(relative))
            for relative, item in known.items()
            for name in item.words & names
        )
        common = {
            name
            for (name, family), count in users.items()
            if sizes[family] >= 20 and count * 2 > sizes[family] and _weight(name) < 0.5
        }
        names -= common
        links: Dict[str, Dict[str, float]] = defaultdict(dict)
        used: Counter = Counter()
        for relative, item in known.items():
            family = _family(relative)
            for name in item.words & names:
                for owner in owners[name]:
                    # A word of another language is a coincidence, not a use.
                    if owner != relative and _family(owner) == family:
                        links[relative][owner] = links[relative].get(owner, 0.0) + _weight(
                            name
                        ) / len(owners[name])
                        used[name] += 1
        nodes = sorted(known)
        if not nodes or not links:
            return []
        rank = dict.fromkeys(nodes, 1 / len(nodes))
        weight = {relative: sum(targets.values()) for relative, targets in links.items()}
        for _round in range(30):
            spread = sum(rank[node] for node in nodes if not weight.get(node))
            fresh = dict.fromkeys(nodes, (0.15 + 0.85 * spread) / len(nodes))
            for relative, targets in links.items():
                for owner, share in targets.items():
                    fresh[owner] += 0.85 * rank[relative] * share / weight[relative]
            rank = fresh
        self.importance = rank  # Breaks ties between hints for a request; see request_hints.
        pointed = {owner for targets in links.values() for owner in targets}
        lines: List[str] = []
        size = 0
        for relative in sorted(nodes, key=lambda node: (-rank[node], node)):
            if relative not in pointed or is_test_file(relative):
                continue
            item = known[relative]
            shown = sorted(
                (symbol for symbol in item.symbols if symbol.depth == 0 and symbol.name in names),
                key=lambda symbol: (-used[symbol.name], symbol.line),
            )[:MAP_SYMBOLS]
            block = [
                relative,
                *(
                    f"  {symbol.line}: {symbol.signature[:100]}"
                    for symbol in sorted(shown, key=lambda symbol: symbol.line)
                ),
            ]
            cost = sum(len(line) + 1 for line in block)
            if size + cost > budget:
                break
            lines.extend(block)
            size += cost
        return lines

    def about(
        self,
        words: str,
        files: Sequence[str],
        embed: Optional[Callable[[List[str]], List[List[float]]]] = None,
        vectors: Optional[Vectors] = None,
        limit: int = ABOUT_LINES,
    ) -> Tuple[List[str], bool]:
        """Return "path:line: signature" for the definitions that fit a description, best first,
        and whether a local model compared their meaning (else their words were compared).

        Words count by how rare they are in the project; a word of the description that is in
        a definition's name or path counts most, one only in its file counts a little.
        """
        turkish = turkish_only(words)  # Said in Turkish, looked for in English.
        wanted = {
            _stem(word.casefold()) for word in WORDS.findall(words) if fold(word) not in turkish
        }
        wanted |= {_stem(word) for word in english_words(words)}
        wanted = {word for word in wanted if len(word) >= 3 and word not in COMMON_WORDS}
        known = self._load(files)
        chunks: List[Tuple[str, Symbol, str]] = [
            (relative, symbol, _chunk(relative, symbol))
            for relative, item in known.items()
            for symbol in item.symbols
            if symbol.depth <= 1
        ]
        if not chunks:
            return [], False
        stems = {
            relative: {_stem(word.casefold()) for word in item.words}
            for relative, item in known.items()
        }
        holding: Counter = Counter(word for found in stems.values() for word in found & wanted)
        rarity = {word: math.log(1 + len(known) / (1 + holding[word])) for word in wanted}
        scores: Dict[int, float] = {}
        for index, (relative, symbol, _text) in enumerate(chunks):
            own = {_stem(part) for part in _parts(symbol.name)}
            own |= {
                _stem(part)
                for piece in PurePosixPath(relative).parts
                for part in _parts(PurePosixPath(piece).stem)
            }
            score = sum(rarity[word] for word in wanted & own)
            # notification and notify: one root, so a part of the credit.
            prefixes = {part[:5] for part in own if len(part) >= 5}
            score += 0.6 * sum(
                rarity[word] for word in wanted - own if len(word) >= 5 and word[:5] in prefixes
            )
            score += 0.25 * sum(rarity[word] for word in (wanted - own) & stems[relative])
            if score and is_test_file(relative):
                score *= 0.5  # A test's long name holds many words; the code it tests comes first.
            if score:
                scores[index] = score
        meaning = False
        if embed is not None and vectors is not None:
            try:
                missing = [
                    text for _r, _s, text in chunks if Vectors.key(text) not in vectors.known
                ]
                missing = missing[:ABOUT_NEW_VECTORS]
                for start in range(0, len(missing), ABOUT_BATCH):
                    batch = missing[start : start + ABOUT_BATCH]
                    for text, vector in zip(batch, embed(batch)):
                        vectors.known[Vectors.key(text)] = vector
                query = embed([words])[0]
                top = max(scores.values(), default=0.0) or 1.0
                closeness = {}
                for index, (_r, _s, text) in enumerate(chunks):
                    vector = vectors.known.get(Vectors.key(text))
                    if vector is not None:
                        closeness[index] = _cosine(query, vector)
                if closeness:
                    # Meaning leads; the words still lift a definition that names what was asked.
                    scores = {
                        index: closeness.get(index, 0.0) + 0.15 * scores.get(index, 0.0) / top
                        for index in set(closeness) | set(scores)
                    }
                    meaning = True
                vectors.save({Vectors.key(text) for _r, _s, text in chunks})
            except (OSError, ValueError, TypeError, IndexError):
                logger.debug("No vectors for the code; words only", exc_info=True)

        def order(index: int) -> Tuple[float, float, str, int]:
            relative, symbol, _text = chunks[index]
            weight = -1.0 if is_test_file(relative) else self.importance.get(relative, 0.0)
            return (-scores[index], -weight, relative, symbol.line)

        best = sorted(scores, key=order)[:limit]
        return [
            f"{chunks[i][0]}:{chunks[i][1].line}: {chunks[i][1].signature[:160]}" for i in best
        ], meaning

    def request_hints(self, request: str, files: Sequence[str]) -> List[str]:
        """Return "path:line: signature" for definitions whose names the request uses, best first.

        An exact name ranks first, then a word of a name, then a top-level definition in a file
        named like a word; among equals, the code the rest of the project uses most, and tests
        last. Common words name nothing and are left out.
        """
        words = {word.casefold() for word in WORDS.findall(request)}
        words |= english_words(request, acts=False)  # A Turkish request, code named in English.
        words = {word for word in words if len(word) >= 3 and word not in COMMON_WORDS}
        if not words:
            return []
        found = []
        for relative, item in self._load(files).items():
            stem = PurePosixPath(relative).stem.casefold()
            for symbol in item.symbols:
                if symbol.name.casefold() in words:
                    score = 3
                elif not words.isdisjoint(_parts(symbol.name)):
                    score = 2
                elif stem in words and symbol.depth == 0:
                    score = 1
                else:
                    continue
                line = f"{relative}:{symbol.line}: {symbol.signature}"
                # Among equals, the code that the rest leans on comes first, tests last.
                weight = -1.0 if is_test_file(relative) else self.importance.get(relative, 0.0)
                found.append((-score, -weight, relative, symbol.line, line))
        found.sort()
        lines: List[str] = []
        size = 0
        for *_order, line in found[:HINT_LINES]:
            if size + len(line) > HINT_CHARS:
                break
            lines.append(line)
            size += len(line)
        return lines


def _stem(word: str) -> str:
    """A word without its plain endings, so that discounts and discount meet."""
    for ending in ("ing", "ies", "es", "ed", "s"):
        if len(word) > len(ending) + 3 and word.endswith(ending):
            return word[: -len(ending)]
    return word


def _chunk(relative: str, symbol: Symbol) -> str:
    """The words a definition is found by: its file, its name split into words, its signature."""
    words = " ".join(sorted(_parts(symbol.name)))
    return f"{relative}: {words}: {symbol.signature[:200]}"


class Vectors:
    """The vectors of a project's definitions for one local model, kept between runs."""

    def __init__(self, root: Path, model: str) -> None:
        digest = hashlib.sha256(f"{root.resolve()}\0{model}".encode("utf-8")).hexdigest()[:32]
        self.path = config_root() / "code_vectors" / f"{digest}.json"
        self.known: Dict[str, List[float]] = {}
        try:
            if self.path.stat().st_size <= MAX_KEPT_BYTES:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("version") == KEPT_VERSION:
                    for key, vector in (data.get("vectors") or {}).items():
                        if isinstance(vector, list) and all(
                            isinstance(x, (int, float)) for x in vector
                        ):
                            self.known[str(key)] = [float(x) for x in vector]
        except (OSError, ValueError):
            self.known = {}

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def save(self, keep: Set[str]) -> None:
        """Keep the vectors of the definitions there are now; those of removed ones go."""
        kept = {
            key: [round(x, 5) for x in vector] for key, vector in self.known.items() if key in keep
        }
        data = json.dumps({"version": KEPT_VERSION, "vectors": kept}, separators=(",", ":"))
        if len(data) > MAX_KEPT_BYTES:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, data.encode("utf-8"))
        except OSError:
            logger.debug("The code vectors were not kept", exc_info=True)


def _cosine(one: Sequence[float], other: Sequence[float]) -> float:
    if not one or len(one) != len(other):
        return 0.0
    size = math.sqrt(sum(a * a for a in one)) * math.sqrt(sum(b * b for b in other))
    return sum(a * b for a, b in zip(one, other)) / size if size else 0.0


@functools.lru_cache(maxsize=65536)  # Asked once for each name a file uses, when the map is ranked.
def _family(relative: str) -> str:
    """Files whose names can refer to each other: JavaScript and TypeScript are one family."""
    suffix = PurePosixPath(relative).suffix
    return {".ts": ".js", ".tsx": ".js", ".jsx": ".js", ".mjs": ".js", ".cjs": ".js"}.get(
        suffix, suffix
    )


@functools.lru_cache(maxsize=65536)
def _weight(name: str) -> float:
    """A long name in parts (read_config, CodeMap) means one thing; a plain word (place) may not."""
    if len(name) >= 8 and ("_" in name or NAME_PARTS.search(name)):
        return 1.0
    if "_" in name or NAME_PARTS.search(name):
        return 0.5
    return 0.1


@functools.lru_cache(maxsize=65_536)
def _parts(name: str) -> FrozenSet[str]:
    """Split a name into its words: calculate_total and calculateTotal both give total."""
    return frozenset(part.casefold() for part in NAME_PARTS.split(name) if part)


def symbols_of(relative: str, text: str) -> List[Symbol]:
    """List what a file defines, in order."""
    suffix = PurePosixPath(relative).suffix
    if suffix == ".py":
        try:
            return _python(ast.parse(text), text.splitlines())
        except (SyntaxError, ValueError, RecursionError):
            return []
    lines = text.splitlines()
    loose = suffix not in {".go", ".rs", ".rb", ".php", ".swift"}
    found: List[Tuple[int, int, str, str]] = []
    for number, line in enumerate(lines, start=1):
        if len(line) > 1_000:
            continue
        for pattern in LANGUAGES.get(suffix, []):
            match = pattern.match(line)
            if match and not (loose and {match["name"], line.split()[0]} & KEYWORDS):
                indent = len(match[1].expandtabs(4))
                found.append((number, indent, match["name"], line.strip().rstrip("{ ")[:160]))
                break
    result = []
    parents: List[int] = []
    for position, (number, indent, name, signature) in enumerate(found):
        while parents and parents[-1] >= indent:
            parents.pop()
        following = (item[0] for item in found[position + 1 :] if item[1] <= indent)
        result.append(
            Symbol(name, number, next(following, len(lines) + 1) - 1, signature, len(parents))
        )
        parents.append(indent)
    return result


def changed_symbols(relative: str, old: str, new: str) -> List[str]:
    """Name what an edit removed, or gave another signature or value."""
    after = {(item.name, " ".join(item.signature.split())) for item in symbols_of(relative, new)}
    if not after and new.strip():
        return []  # Not code, or broken right now.
    return list(
        dict.fromkeys(
            item.name
            for item in symbols_of(relative, old)
            if (item.name, " ".join(item.signature.split())) not in after
        )
    )


def _python(tree: ast.AST, lines: List[str], depth: int = 0) -> List[Symbol]:
    found = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            until = node.body[0].lineno if node.body else node.lineno
            head = " ".join(part.strip() for part in lines[node.lineno - 1 : max(until - 1, 1)])
            head = head or lines[node.lineno - 1].strip()
            if until <= node.lineno:
                head = lines[node.lineno - 1].strip()
            signature = head.split('"""')[0].strip().rstrip(":")[:200]
            end = getattr(node, "end_lineno", None) or node.lineno
            found.append(Symbol(node.name, node.lineno, end, signature, depth))
            found.extend(_python(node, lines, depth + 1))
        elif depth == 0 and isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    end = getattr(node, "end_lineno", None) or node.lineno
                    text = lines[node.lineno - 1].strip()[:120]
                    found.append(Symbol(target.id, node.lineno, end, text, depth))
    return found


def _around(symbols: Sequence[Symbol], line: int) -> str:
    """Name the innermost definition a line belongs to."""
    inside: Optional[Symbol] = None
    for symbol in symbols:
        if symbol.line <= line <= symbol.end and (inside is None or symbol.line >= inside.line):
            inside = symbol
    return inside.name if inside else ""


CODE_MAP_SPEC: Dict[str, Any] = {
    "name": "code_map",
    "description": "Find your way in the code without reading whole files. With symbol: where a "
    "function, class, or constant is defined, and every place that uses it, with the function "
    "around it; better than search before you change or rename something. With path of a file: what "
    "it defines, with line numbers. With path of a folder, or nothing: the definitions that most "
    "other files use. With about: the definitions that fit a description, when you do not know "
    "the names.",
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "One exact name, such as parse_config"},
            "path": {"type": "string", "description": "A file or folder of the project"},
            "about": {
                "type": "string",
                "description": "What the code you look for does, in plain words, such as "
                "'where discount codes are checked': the definitions that fit, best first",
            },
        },
        "required": [],
    },
}
