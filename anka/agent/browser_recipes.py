# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Browser recipes: a page task learned once from the user's steps, kept as YAML, run again.

Learning runs the steps in Anka's own browser, and writes down, for each step, the element it
used by its role and name, and what must be on the page afterwards. Running a recipe finds those
elements again by role and name; the model is asked only when one is not on the page. A step
that may send, buy, delete or sign in is asked about each time, also when a recipe runs by itself,
and a site the user did not allow is not opened. A recipe is a file in the user's own folder; a
project's files never add one, and nothing in a recipe names a password, a key or a right.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote, urlsplit

import yaml

from anka.agent import browse
from anka.cli.language import t
from anka.workspace import config_root

FOLDER = "browser-recipes"
SUFFIX = ".yaml"
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
BLANK = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")
MAX_STEPS = 20
MAX_TEXT = 500
DO = ("open", "click", "type")
KEYS = frozenset({"do", "url", "role", "name", "text", "enter", "host", "ask"})
# Keys a recipe file may never carry: they would choose a secret, a model or a right.
FORBIDDEN = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "cookie",
        "cookies",
        "key",
        "api_key",
        "model",
        "provider",
        "server",
        "allow",
        "permission",
        "permissions",
        "approve",
        "approval",
    }  # fmt: skip
)
# Steps that send, buy, delete or sign in: the user is asked each time; a recipe names no yes.
NO_TARGET = 'There is no "{name}" on the page now. Ask the model with browse, or say which one.'
NOT_ALLOWED = (
    "The site {place} is not allowed in this conversation; open it by its address to allow it."
)
REFUSED_FIELD = "Anka does not type into this field: {why}"
CHECK_FAILED = "The page is not as the step expects after: {step}"


class RecipeError(Exception):
    """A recipe or a step that cannot be used; the text is for the user."""


def folder() -> Path:
    """The user's own folder for browser recipes; the project cannot add files to it."""
    return config_root() / FOLDER


def path_of(name: str) -> Path:
    if not NAME.fullmatch(name):
        raise RecipeError(t("A recipe name has only a-z, digits, - and _, at most 64 characters"))
    return folder() / f"{name}{SUFFIX}"


def blanks_of(text: str) -> List[str]:
    """The blank names ({name}) in a text, in the order they first come."""
    found: List[str] = []
    for name in BLANK.findall(text):
        if name not in found:
            found.append(name)
    return found


def fill(text: str, values: Dict[str, str]) -> str:
    """Put the values in the blanks; a blank without a value is an error, not left as it is."""
    missing = [name for name in blanks_of(text) if name not in values]
    if missing:
        raise RecipeError(t("Say the value for {name}", name=missing[0]))
    return BLANK.sub(lambda match: values[match.group(1)], text)


def _authority(url: str) -> str:
    """Scheme, host and port of an address: the part a blank may never stand in."""
    scheme, _, rest = url.partition("://")
    return scheme + "://" + re.split(r"[/?#]", rest, maxsplit=1)[0]


def fill_url(url: str, values: Dict[str, str]) -> str:
    """An address with its values: each one is percent-encoded and may only stand in the path or query.

    The host is fixed when the recipe is learned: a blank in the scheme, host or port is refused
    when the recipe is read, so a value can never send the browser to another site.
    """
    if "{" in _authority(url):
        raise RecipeError(t("A blank may not stand in the address of the site, only after it"))
    missing = [name for name in blanks_of(url) if name not in values]
    if missing:
        raise RecipeError(t("Say the value for {name}", name=missing[0]))
    return BLANK.sub(lambda match: quote(values[match.group(1)], safe=""), url)


def validate(data: Any, label: str = "recipe") -> Dict[str, Any]:
    """The recipe as a dict if it is well formed; RecipeError with the first problem otherwise."""
    if not isinstance(data, dict):
        raise RecipeError(
            t("{label}: a recipe is a list of keys: name, description, steps", label=label)
        )
    for key in data:
        if str(key).lower() in FORBIDDEN:
            raise RecipeError(
                t(
                    "{label}: '{key}' is not allowed: a recipe chooses no secret or right",
                    label=label,
                    key=key,
                )
            )
    name = str(data.get("name", ""))
    if not NAME.fullmatch(name):
        raise RecipeError(t("{label}: the name has only a-z, digits, - and _", label=label))
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS:
        raise RecipeError(
            t("{label}: a recipe has 1 to {count} steps", label=label, count=MAX_STEPS)
        )
    for number, step in enumerate(steps, 1):
        _check_step(step, number, label)
    return data


def _check_step(step: Any, number: int, label: str) -> None:
    where = f"{label} step {number}"
    if not isinstance(step, dict):
        raise RecipeError(t("{where}: a step is a list of keys such as do: click", where=where))
    for key in step:
        if key not in KEYS:
            raise RecipeError(t("{where}: unknown or forbidden key '{key}'", where=where, key=key))
    do = step.get("do")
    if do not in DO:
        raise RecipeError(t("{where}: do is one of open, click, type", where=where))
    for key in ("url", "name", "role", "text", "host"):
        if key in step and (not isinstance(step[key], str) or len(step[key]) > MAX_TEXT):
            raise RecipeError(
                t(
                    "{where}: {key} is text of at most {count} characters",
                    where=where,
                    key=key,
                    count=MAX_TEXT,
                )
            )
    if do == "open" and not str(step.get("url", "")).startswith(("http://", "https://")):
        raise RecipeError(t("{where}: an open step needs a web address", where=where))
    if do == "open" and "{" in _authority(str(step["url"])):
        raise RecipeError(
            t(
                "{where}: a blank may not stand in the address of the site, only after it",
                where=where,
            )
        )
    if do in ("click", "type") and not str(step.get("name", "")).strip():
        raise RecipeError(t("{where}: a {do} step names the thing on the page", where=where, do=do))
    if do == "type" and "text" not in step:
        raise RecipeError(t("{where}: a type step has the text to type", where=where))


def dump(recipe: Dict[str, Any]) -> str:
    return yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False)


def parse(text: str, label: str = "recipe") -> Dict[str, Any]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RecipeError(t("{label} is not readable YAML", label=label)) from exc
    return validate(data, label)


def save(recipe: Dict[str, Any]) -> Path:
    """Write the recipe whole or not at all: a file is first made beside it, then replaced."""
    validate(recipe)
    target = path_of(recipe["name"])
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=SUFFIX)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(dump(recipe))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, target)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise
    return target


def load(name: str) -> Dict[str, Any]:
    path = path_of(name)
    if not path.is_file():
        raise RecipeError(t("There is no browser recipe named {name}", name=name))
    try:
        return parse(path.read_text(encoding="utf-8"), path.name)
    except (OSError, UnicodeDecodeError) as exc:
        raise RecipeError(t("{label} cannot be read as text", label=path.name)) from exc


def names() -> List[str]:
    if not folder().is_dir():
        return []
    return sorted(p.stem for p in folder().glob(f"*{SUFFIX}") if NAME.fullmatch(p.stem))


# Words that split a request into steps: commas, semicolons, new lines and "then" in two languages.
# Words that end a step: commas, semicolons and new lines, and "then" in two languages. A comma
# inside quotes is part of the text, so quoted parts are hidden while the words are split.
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|'[^']*'|‘[^’]*’")
THEN = re.compile(r"\s*(?:\bthen\b|\bsonra\b|\bdaha sonra\b)\s*", re.IGNORECASE)
# Turkish puts the verb last and the object with an ending: "python.org'u aç", "Kaydet düğmesine bas".
# Matching runs on a copy where capital İ and I become i, the same length, so positions still match.
ASCII_CAPITALS = str.maketrans({"İ": "i", "I": "i"})
ENDING = r"(?:['’][a-zçğıöşü]+)?"
OBJECT_WORDS = r"(?:düğmesine|düğmeye|düğmesini|düğmeyi|butonuna|butonu|bağlantıya|bağlantıyı|linkine|linki|sonucu|sonuca|öğesine|öğeyi)"
OPEN_EN = re.compile(r"^(?:open|go to|visit)\s+(\S+)$", re.IGNORECASE)
OPEN_TR = re.compile(
    rf"^(\S+?){ENDING}\s+(?:aç|ac|git|gidin|siteye git|ziyaret et)$", re.IGNORECASE
)
TYPE_EN = re.compile(
    r"^(?:search for|search|type|write)\s+(.+?)(?:\s+(?:into|in)\s+(.+))?$", re.IGNORECASE
)
TYPE_TR = re.compile(
    r"^(?:(.+?)\s+(?:kutusuna|alanına|alanina|kutusu|alanı)\s+)?(.+?)\s+(?:yaz|ara|girin|gir)$",
    re.IGNORECASE,
)
CLICK_EN = re.compile(r"^(?:click|press|open|tap)\s+(.+)$", re.IGNORECASE)
CLICK_TR = re.compile(rf"^(.+?){ENDING}\s+(?:tıkla|tıklayın|bas|basın|aç|açın)$", re.IGNORECASE)
TRAILING_OBJECT = re.compile(rf"\s+{OBJECT_WORDS}$", re.IGNORECASE)
FIRST = re.compile(
    r"^(?:the )?first (?:result|link)$|^ilk (?:sonuç|sonucu|sonuca|bağlantı|bağlantıyı|bağlantıya)$",
    re.IGNORECASE,
)
SEARCH_WORDS = frozenset({"arama", "search", "ara"})


def split_words(words: str) -> List[str]:
    """The steps of a learn request: split at commas, semicolons, new lines and "then", not in quotes."""
    masked = QUOTED.sub(lambda m: m.group(0).replace(",", "\x00").replace(";", "\x01"), words)
    parts = []
    for piece in re.split(r"[,;\n]", masked):
        for step in THEN.split(piece):
            step = step.replace("\x00", ",").replace("\x01", ";").strip(" .")
            if step:
                parts.append(step)
    return parts


def _unquote(text: str) -> str:
    """The name without quotes, and without the ending that Turkish puts after an apostrophe."""
    text = text.strip()
    for left, right in (('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’")):
        if len(text) >= 2 and text[0] == left and text[-1] == right:
            return text[1:-1].strip()
    return text


def _plain(part: str, found, group: int) -> str:
    """The text of a match, taken from the original words at the same place."""
    start, end = found.span(group)
    return _unquote(part[start:end])


def _step_of(part: str) -> Optional[Dict[str, Any]]:
    """One step of plain words, or None when no form of the step is known."""
    key = part.translate(ASCII_CAPITALS)
    if found := OPEN_EN.match(key):
        url = part[found.start(1) : found.end(1)]
    elif (found := OPEN_TR.match(key)) and ("." in found.group(1) or "/" in found.group(1)):
        url = _plain(part, found, 1)
    else:
        url = None
    if url is not None:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        return {"do": "open", "url": url}
    if found := TYPE_EN.match(key):
        return {"do": "type", "name": _plain(part, found, 2) if found.group(2) else "",
                "text": _plain(part, found, 1)}  # fmt: skip
    if found := TYPE_TR.match(key):
        field = _plain(part, found, 1) if found.group(1) else ""
        text = _plain(part, found, 2)
        return {"do": "type", "name": "" if field.lower() in SEARCH_WORDS else field, "text": text}
    if found := CLICK_EN.match(key):
        return {"do": "click", "name": _plain(part, found, 1)}
    if found := CLICK_TR.match(key):
        name = _plain(part, found, 1)
        if not FIRST.match(name):  # "ilk sonucu" names the first result; other objects are cut
            name = TRAILING_OBJECT.sub("", name)
        return {"do": "click", "name": name}
    if FIRST.match(part.strip()):
        return {"do": "click", "name": part.strip()}
    return None


def plan_of(words: str) -> List[Dict[str, Any]]:
    """Steps as the user wrote them. Targets are found later, on the page itself.

    Each step is one of: open an address, type text into a named field (default: the search
    field), or click a named thing. A step matching none of the forms is named in the error;
    nothing is guessed or dropped.
    """
    steps: List[Dict[str, Any]] = []
    for part in split_words(words):
        step = _step_of(part)
        if step is None:
            raise RecipeError(
                t(
                    'Anka does not know this step: "{part}". Say it as open, search for, or click; in Turkish: aç, ara, tıkla.',
                    part=part,
                )
            )
        steps.append(step)
    if not steps or len(steps) > MAX_STEPS:
        raise RecipeError(t("A recipe has 1 to {count} steps", count=MAX_STEPS))
    return steps


def _host_place(url: str) -> str:
    """Host and port, as the browser's own rules write them; see pages.blocked_reason."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


Allow = Callable[[str], bool]
Confirm = Callable[[str], bool]


def _no(_: str) -> bool:
    """The default answer: nothing is allowed and nothing is confirmed unless the user said so."""
    return False


def _item_for(browsing: Any, step: Dict[str, Any], fields: bool) -> Optional[Dict[str, Any]]:
    """The listed thing a step names: by its exact name, or the first result for "first result"."""
    name = str(step.get("name", ""))
    if FIRST.match(name.strip()):
        for item in browsing.items:
            if item.get("role") == "link" and str(item.get("name") or "").strip():
                return item
        return None
    number = browsing.number_named(name, fields)
    if number is None:
        return None
    return next(item for item in browsing.items if item["id"] == number)


def _risky_name(step: Dict[str, Any]) -> bool:
    return bool(step.get("ask")) or bool(browse.RISKY.search(str(step.get("name") or "")))


def _search_field(browsing: Any) -> Optional[Dict[str, Any]]:
    """The first search box of the page: the field a plain "search for" means when it names none."""
    for item in browsing.items:
        if item.get("field") and (
            item.get("type") == "search" or item.get("role") in ("searchbox", "search")
        ):
            return item
    return None


def _ask_text(step: Dict[str, Any]) -> str:
    """What the user is asked about a step, in plain words."""
    if step.get("do") == "open":
        return f"open {step.get('url', '')}"
    return f'{step.get("do")} "{step.get("name", "")}"'


def _check_after(browsing: Any, step: Dict[str, Any], typed: str, listing: str) -> bool:
    """The page is as the step expects: on the host it was on, and showing what was typed."""
    host = step.get("host")
    if host and (urlsplit(browsing.url).hostname or "") != host:
        return False
    if typed and typed.lower() not in listing.lower():
        return False
    return True


def _place_allowed(browsing: Any, url: str, allow: Allow) -> Optional[str]:
    place = _host_place(url)
    if place in browsing.places:
        return None
    if allow(place):
        browsing.places.add(place)
        return None
    return t(NOT_ALLOWED, place=place)


def run(
    recipe: Dict[str, Any],
    values: Dict[str, str],
    browsing: Any,
    allow: Allow = _no,
    confirm: Confirm = _no,
    locate: Optional[Callable[[Dict[str, Any]], Optional[int]]] = None,
) -> str:
    """Run the recipe on the browser; returns what was done. Raises RecipeError where it stops.

    ``allow`` answers for a site not yet allowed; ``confirm`` for a step that may send, buy,
    delete or sign in, which is asked about each time; ``locate`` is the model's help, asked only
    for a thing that is not on the page. The default answers refuse, so an unattended run stops.
    """
    try:
        return _run(recipe, values, browsing, allow, confirm, locate)
    except browse.BrowseError as exc:
        raise RecipeError(str(exc)) from exc


def _run(recipe, values, browsing, allow, confirm, locate) -> str:
    done: List[str] = []
    for number, step in enumerate(recipe["steps"], 1):
        label = _ask_text(step)
        if step["do"] == "open":
            url = fill_url(step["url"], values)
            refused = _place_allowed(browsing, url, allow)
            if refused:
                raise RecipeError(refused)
            listing = browsing.open(url, browsing.places)
            if not _check_after(browsing, step, "", listing):
                raise RecipeError(t(CHECK_FAILED, step=label))
            done.append(f"{number}. opened {url}")
            continue
        fields = step["do"] == "type"
        item = _item_for(browsing, step, fields)
        # The model is asked only for a thing that is not on the page, and never for a step that
        # may send, buy, delete or sign in: such a step is found by its own name, or not at all.
        if item is None and locate is not None and not _risky_name(step):
            number_found = locate(step, browsing.items)
            item = next((i for i in browsing.items if i["id"] == number_found), None)
        if item is None:
            raise RecipeError(t(NO_TARGET, name=step.get("name", "")))
        risky = bool(step.get("ask")) or browse.risky(item, remote=browse.is_remote(browsing.url))
        if risky and not confirm(f"{label}"):
            raise RecipeError(t("Not done: {label} needs your yes each time.", label=label))
        typed = ""
        if fields:
            reason = browse.refused_field(item)
            if reason:
                raise RecipeError(t(REFUSED_FIELD, why=reason))
            typed = fill(str(step.get("text", "")), values)
            listing, _ = browsing.perform("type", item["id"], typed, enter=bool(step.get("enter")))
        else:
            listing, _ = browsing.perform("click", item["id"], "", submit=risky)
        if not _check_after(browsing, step, typed, listing):
            raise RecipeError(t(CHECK_FAILED, step=label))
        done.append(f"{number}. {label}")
    return "\n".join(done)


def learn(
    name: str,
    description: str,
    words: str,
    browsing: Any,
    allow: Allow = _no,
    confirm: Confirm = _no,
) -> Dict[str, Any]:
    """Run the user's steps once on the browser, and keep them as a recipe; nothing is kept on error.

    Typed text becomes a blank: the first one is {input}, the next {input2}, and so on, so that
    "do NAME for Z" puts Z in the first. The steps are saved only when all of them worked.
    """
    try:
        return _learn(name, description, words, browsing, allow, confirm)
    except browse.BrowseError as exc:
        raise RecipeError(str(exc)) from exc


def _learn(name, description, words, browsing, allow, confirm) -> Dict[str, Any]:
    steps = plan_of(words)
    recorded: List[Dict[str, Any]] = []
    values: Dict[str, str] = {}
    blanks = 0
    for step in steps:
        if step["do"] == "open":
            refused = _place_allowed(browsing, step["url"], allow)
            if refused:
                raise RecipeError(refused)
            browsing.open(step["url"], browsing.places)
            recorded.append(
                {"do": "open", "url": step["url"], "host": urlsplit(browsing.url).hostname or ""}
            )
            continue
        fields = step["do"] == "type"
        if fields and not step.get("name"):
            item = _search_field(browsing)
        else:
            item = _item_for(browsing, step, fields)
        if item is None:
            raise RecipeError(t(NO_TARGET, name=step.get("name", "")))
        if fields:
            reason = browse.refused_field(item)
            if reason:
                raise RecipeError(t(REFUSED_FIELD, why=reason))
            blanks += 1
            key = "input" if blanks == 1 else f"input{blanks}"
            values[key] = step["text"]
            text = "{" + key + "}"
            enter = item.get("role") in ("searchbox", "search") or item.get("type") == "search"
            browsing.perform("type", item["id"], step["text"], enter=enter)
            recorded.append(
                {
                    "do": "type",
                    "role": item.get("role") or item.get("tag") or "",
                    "name": item["name"],
                    "text": text,
                    "enter": enter,
                }  # fmt: skip
            )
            continue
        risky = browse.risky(item, remote=browse.is_remote(browsing.url))
        if risky and not confirm(f'click "{item["name"]}"'):
            raise RecipeError(
                t(
                    'Not learned: "{name}" may send, buy or delete; it is asked each time.',
                    name=item["name"],
                )
            )
        browsing.perform("click", item["id"], "", submit=risky)
        recorded.append(
            {
                "do": "click",
                "role": item.get("role") or item.get("tag") or "",
                "name": item["name"],
                "host": urlsplit(browsing.url).hostname or "",
                "ask": risky,
            }  # fmt: skip
        )
    recipe = {
        "name": name,
        "description": description.strip(),
        "inputs": sorted(values, key=lambda k: (len(k), k)),
        "sample": dict(values),
        "steps": recorded,
    }
    validate(recipe)
    return recipe
