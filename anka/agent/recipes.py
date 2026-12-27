# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Recipes: a plan of steps in a file that a person can read, run again, and check between steps.

A recipe is a Markdown file: a short head (``description``, ``inputs``), then one ``## N. Title``
per step. A step with ``agent`` is a reader: a specialist that changes nothing, so ready readers
run side by side. A step without one is a writer: writers run one at a time, and a ``check``
command must pass before the next step begins. Nothing in a recipe names a model, a provider,
a server or a right; those come from the user.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from anka.agent import instructions, trust
from anka.agent.specialists import Specialist, find_specialists
from anka.cli.language import t
from anka.company import shared
from anka.workspace import config_root

FOLDER = "recipes"
PROJECT_FOLDER = ".anka/recipes"
STATE_FOLDER = "recipe-runs"
MAX_STEPS = 12
MAX_STEP_BYTES = 8 * 1024
MAX_TRIES = 3
DEFAULT_TRIES = 2
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
INPUT = re.compile(r"[A-Za-z0-9_-]{1,64}")
FIELD = re.compile(r"^([a-z_]+)\s*:\s*(.*)$")
HEADING = re.compile(r"^##\s+(.*)$")
NUMBERED = re.compile(r"^(\d{1,3})[.)]?\s+(\S.*)$")
PLACE = re.compile(r"\{(result of (\d{1,3})|[A-Za-z0-9_-]{1,64})\}")
RESULT = re.compile(r"\{result of (\d{1,3})\}")
HEAD_KEYS = ("description", "inputs")
STEP_KEYS = ("agent", "needs", "check", "tries", "ask")
# Keys that would let a file choose the model, the server or the rights: refused everywhere.
FORBIDDEN = (
    "model", "provider", "server", "url", "base_url", "endpoint", "key", "api_key", "effort",
    "budget", "allow", "tools", "permission", "permissions", "approval", "sandbox", "mode",
)  # fmt: skip

BAD_NAME = "A recipe name has only the letters a-z, digits, - and _, at most 64 characters"
NO_FILE = "There is no recipe named {name}"
UNSAFE = "{label} is a link out of the project"
UNREADABLE = "{label} cannot be read as text"
NOT_FIELD = "{label} line {line}: a head line is a key and a value, such as description: ..."
UNKNOWN_KEY = "{label} line {line}: unknown key '{key}'"
FORBIDDEN_KEY = "{label} line {line}: '{key}' is not allowed: a recipe does not choose a model, provider, server or rights"  # noqa: E501
TWICE = "{label} line {line}: '{key}' is given twice"
NO_DESCRIPTION = "{label}: the head needs a description"
BAD_INPUTS = "{label} line {line}: inputs are a list such as [file, goal], without repeats"
NO_STEPS = "{label} has no steps: add a line like ## 1. Find the places"
NO_STEP_NUMBER = "{label} line {line}: a step heading is ## 1. Title"
DUPLICATE = "{label} line {line}: step {number} is given twice"
TOO_BIG = "{label} line {line}: a step is longer than 8 KB"
TOO_MANY = "A recipe has at most 12 steps; this one has {count}"
BAD_AGENT = "{label} line {line}: agent is the name of a specialist, such as reader"
BAD_NEEDS = "{label} line {line}: needs are step numbers, such as 1, 2"
BAD_TRIES = "{label} line {line}: tries is a number from 1 to {most}"
BAD_ASK = "{label} line {line}: ask is true or false"
NO_CHECK = "{label} line {line}: check is a command, such as pytest -q tests"
NEEDS_UNKNOWN = "{label}: step {number} needs step {other}, which is not in the recipe"
RESULT_UNKNOWN = "{label} line {line}: the result of step {other} is not a step of the recipe"
RESULT_LATER = "{label} line {line}: the result of step {other} is a later step; use one before it"
NEEDS_LOOP = "{label}: step {number} waits for itself through other steps"
NO_TEXT = "{label} line {line}: step {number} says nothing to do"
UNDO_REFUSED = "Step {number}: its change could not be taken back, so nothing is run again yet"
MISSING_INPUT = "The recipe needs the input {name}: give it as --input {name}=..."
UNKNOWN_INPUT = "The recipe has no input named {name}"
BAD_INPUT = "An input is written name=value"


class RecipeError(RuntimeError):
    """A problem to tell the user; ``text`` and ``values`` let the console translate it."""

    def __init__(self, text: str, **values: Any) -> None:
        super().__init__(text.format(**values))
        self.text, self.values = text, values


@dataclass
class Step:
    number: str
    title: str
    task: str
    agent: str = ""
    needs: Tuple[str, ...] = ()
    check: str = ""
    tries: int = DEFAULT_TRIES
    # A step marked "ask: true" waits for the user's yes before it starts; a run stops there.
    ask: bool = False
    line: int = 0
    # Where the text uses the result of a step: (line, number). Each one counts as a need.
    refs: Tuple[Tuple[int, str], ...] = ()

    @property
    def reader(self) -> bool:
        return bool(self.agent)


@dataclass
class Recipe:
    name: str
    description: str
    inputs: Tuple[str, ...]
    steps: List[Step]
    digest: str
    path: Optional[Path] = None
    own: bool = False
    # A recipe of the team's shared setup: its first run asks, and shows its commands first.
    team: bool = False

    def step(self, number: str) -> Step:
        return next(item for item in self.steps if item.number == number)


@dataclass
class Outcome:
    """What one attempt of a step gave: ok when it applied or answered."""

    ok: bool
    text: str = ""
    cost: float = 0.0
    checkpoint: str = ""
    reason: str = ""
    # The files the attempt changed, with the hash each has now; empty for a reader.
    files: Dict[str, str] = field(default_factory=dict)
    # Whether another try may help: not after the user stopped it, for example.
    again: bool = False


@dataclass
class Progress:
    """What is done, kept between runs in the user's data folder."""

    name: str
    digest: str
    inputs: Dict[str, str] = field(default_factory=dict)
    done: Dict[str, str] = field(default_factory=dict)
    checkpoints: Dict[str, str] = field(default_factory=dict)
    # Per finished step: each file it changed, with the hash it had when the step finished.
    files: Dict[str, Dict[str, str]] = field(default_factory=dict)
    spent: float = 0.0
    # The step whose failure stopped the last run; "" when the last batch went through.
    failed: str = ""
    # Per finished step: the digest of its text then, to tell when the recipe has changed it.
    texts: Dict[str, str] = field(default_factory=dict)
    # Steps marked "ask: true" that the user said yes to, by number.
    allowed: List[str] = field(default_factory=list)


@dataclass
class Stop:
    """Why a run stopped: the step, why, and the last output of its check."""

    number: str
    reason: str
    output: str = ""
    # True when the step's change could not be taken back; the files keep it.
    kept: bool = False


@dataclass
class Report:
    finished: bool
    stop: Optional[Stop] = None


# The steps' doers and checks come from the caller: the console, or a test with scripted answers.
Doer = Callable[[str, str, float, str], Awaitable[Outcome]]
Checker = Callable[[str], Awaitable[Tuple[bool, str]]]
Announce = Callable[[Step, str, int], None]


@dataclass
class Runner:
    do: Doer
    check: Checker
    undo: Callable[[str], None] = lambda checkpoint: None
    # Asked before a step marked "ask: true" starts, where someone is there to answer; None: no one.
    ask: Optional[Callable[[Step], Awaitable[bool]]] = None


def parse(text: str, name: str, label: str = "recipe.md", own: bool = False) -> Recipe:
    """Read a recipe; an error names the line that is wrong."""
    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if HEADING.match(line)), len(lines))
    head: Dict[str, Tuple[int, str]] = {}
    for index, line in enumerate(lines[:first]):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        found = FIELD.match(line.strip())
        if found is None:
            raise RecipeError(NOT_FIELD, label=label, line=index + 1)
        key, value = found.group(1), found.group(2).strip()
        _refuse(key, label, index + 1, HEAD_KEYS)
        if key in head:
            raise RecipeError(TWICE, label=label, line=index + 1, key=key)
        head[key] = (index + 1, value)
    description = head.get("description", (0, ""))[1]
    if not description:
        raise RecipeError(NO_DESCRIPTION, label=label)
    inputs = _inputs(head.get("inputs"), label)
    steps = _steps(lines, first, label)
    _check_needs(steps, label)
    return Recipe(
        name=name,
        description=" ".join(description.split())[:500],
        inputs=inputs,
        steps=steps,
        digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        own=own,
    )


def _refuse(key: str, label: str, line: int, allowed: Tuple[str, ...]) -> None:
    if key in FORBIDDEN:
        raise RecipeError(FORBIDDEN_KEY, label=label, line=line, key=key)
    if key not in allowed:
        raise RecipeError(UNKNOWN_KEY, label=label, line=line, key=key)


def _inputs(given: Optional[Tuple[int, str]], label: str) -> Tuple[str, ...]:
    if given is None or not given[1]:
        return ()
    line, value = given
    if not (value.startswith("[") and value.endswith("]")):
        raise RecipeError(BAD_INPUTS, label=label, line=line)
    names = [part.strip() for part in value[1:-1].split(",") if part.strip()]
    if not all(INPUT.fullmatch(item) for item in names) or len(set(names)) != len(names):
        raise RecipeError(BAD_INPUTS, label=label, line=line)
    return tuple(names)


def _steps(lines: List[str], first: int, label: str) -> List[Step]:
    starts = [i for i in range(first, len(lines)) if HEADING.match(lines[i])]
    if not starts:
        raise RecipeError(NO_STEPS, label=label)
    if len(starts) > MAX_STEPS:
        raise RecipeError(TOO_MANY, count=len(starts))
    steps: List[Step] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        block = lines[start:end]
        if len("\n".join(block).encode("utf-8")) > MAX_STEP_BYTES:
            raise RecipeError(TOO_BIG, label=label, line=start + 1)
        heading = HEADING.match(lines[start]).group(1).strip()  # type: ignore[union-attr]
        numbered = NUMBERED.match(heading)
        if numbered is None:
            raise RecipeError(NO_STEP_NUMBER, label=label, line=start + 1)
        number = str(int(numbered.group(1)))
        if any(item.number == number for item in steps):
            raise RecipeError(DUPLICATE, label=label, line=start + 1, number=number)
        step = Step(number, numbered.group(2).strip(), "", line=start + 1)
        # The lines right under the heading that are key: value are the step's settings.
        leading, rest, refs = True, [], []
        for offset, line in enumerate(block[1:], start=1):
            stripped, found = line.strip(), FIELD.match(line.strip())
            if leading and not stripped:
                continue
            if leading and found:
                key = found.group(1)
                if key not in STEP_KEYS + FORBIDDEN:
                    raise RecipeError(UNKNOWN_KEY, label=label, line=start + offset + 1, key=key)
                _set(step, key, found.group(2).strip(), start + offset + 1, label)
                continue
            leading = False
            rest.append(line)
            refs += [
                (start + offset + 1, str(int(found.group(1)))) for found in RESULT.finditer(line)
            ]
        step.task = "\n".join(rest).strip()
        step.refs = tuple(refs)
        if not step.task:
            raise RecipeError(NO_TEXT, label=label, line=start + 1, number=number)
        steps.append(step)
    return steps


def _set(step: Step, key: str, value: str, line: int, label: str) -> None:
    _refuse(key, label, line, STEP_KEYS)
    if key == "agent":
        if not NAME.fullmatch(value):
            raise RecipeError(BAD_AGENT, label=label, line=line)
        step.agent = value
    elif key == "needs":
        names = re.findall(r"\d{1,3}", value)
        if not names or re.sub(r"[\d\s,]", "", value):
            raise RecipeError(BAD_NEEDS, label=label, line=line)
        step.needs = tuple(dict.fromkeys(str(int(item)) for item in names))
    elif key == "check":
        if not value:
            raise RecipeError(NO_CHECK, label=label, line=line)
        step.check = value
    elif key == "tries":
        if not value.isdigit() or not 1 <= int(value) <= MAX_TRIES:
            raise RecipeError(BAD_TRIES, label=label, line=line, most=MAX_TRIES)
        step.tries = int(value)
    elif key == "ask":
        if value.lower() not in ("true", "false"):
            raise RecipeError(BAD_ASK, label=label, line=line)
        step.ask = value.lower() == "true"


def _check_needs(steps: List[Step], label: str) -> None:
    numbers = {step.number for step in steps}
    for step in steps:
        for line, other in step.refs:
            if other not in numbers:
                raise RecipeError(RESULT_UNKNOWN, label=label, line=line, other=other)
            if int(other) >= int(step.number):
                raise RecipeError(RESULT_LATER, label=label, line=line, other=other)
        # A step that uses the result of another waits for it, without a needs line.
        step.needs = tuple(dict.fromkeys([*step.needs, *(other for _, other in step.refs)]))
    for step in steps:
        for other in step.needs:
            if other not in numbers:
                raise RecipeError(NEEDS_UNKNOWN, label=label, number=step.number, other=other)
    by_number = {step.number: step for step in steps}
    state: Dict[str, int] = {}  # 1: on the way, 2: checked

    def visit(number: str) -> None:
        if state.get(number) == 1:
            raise RecipeError(NEEDS_LOOP, label=label, number=number)
        if state.get(number) == 2:
            return
        state[number] = 1
        for other in by_number[number].needs:
            visit(other)
        state[number] = 2

    for step in steps:
        visit(step.number)


def fill(text: str, inputs: Dict[str, str], done: Dict[str, str]) -> str:
    """Put in the inputs and the results of earlier steps. A result is quoted, so it reads as data."""

    def put(found: Any) -> str:
        key = found.group(1)
        if found.group(2):
            result = done.get(str(int(found.group(2))), "")
            return "\n".join(f"> {line}" for line in result.splitlines()) or "(no result)"
        if key in inputs:
            return inputs[key]
        if key == "input" and len(inputs) == 1:  # {input} is the one input a recipe has
            return next(iter(inputs.values()))
        return found.group()

    return PLACE.sub(put, text)


def ready(recipe: Recipe, done: Dict[str, str]) -> List[Step]:
    return [
        step
        for step in recipe.steps
        if step.number not in done and all(other in done for other in step.needs)
    ]


async def run(
    recipe: Recipe,
    progress: Progress,
    runner: Runner,
    budget: float,
    save: Callable[[Progress], None],
    announce: Announce = lambda step, status, attempt: None,
) -> Report:
    """Carry out the steps that are not done. Ready readers run side by side; a writer runs alone."""
    while True:
        waiting = ready(recipe, progress.done)
        if not waiting:
            if len(progress.done) == len(recipe.steps):
                return Report(finished=True)
            return Report(finished=False, stop=Stop("", "blocked"))  # Not reachable after parsing.
        readers = [step for step in waiting if step.reader]
        batch = readers or waiting[:1]
        share = max(0.0, budget - progress.spent) / len(batch)
        stops = await asyncio.gather(
            *(_step(step, progress, runner, share, save, announce) for step in batch)
        )
        progress.failed = next((stop.number for stop in stops if stop is not None), "")
        save(progress)  # The money spent counts for the next run, also when a step stopped.
        for stop in stops:
            if stop is not None:
                return Report(finished=False, stop=stop)


async def _step(
    step: Step,
    progress: Progress,
    runner: Runner,
    share: float,
    save: Callable[[Progress], None],
    announce: Announce,
) -> Optional[Stop]:
    if step.ask:
        # Waits for the user's yes: nothing of the step has run, so nothing needs taking back.
        # A yes given here counts for this one run only: it is not kept in the state.
        allowed = step.number in progress.allowed
        if not allowed and (runner.ask is None or not await runner.ask(step)):
            return Stop(step.number, "waits for your yes")
        progress.allowed = [number for number in progress.allowed if number != step.number]
    base = fill(step.task, progress.inputs, progress.done)
    request, output, spent = base, "", 0.0
    made: List[str] = []  # The checkpoints of this step's tries, oldest first.
    for attempt in range(1, step.tries + 1):
        if share - spent <= 0:
            return _take_back(step, Stop(step.number, "budget"), made, runner, announce)
        announce(step, "start", attempt)
        outcome = await runner.do(request, step.agent, share - spent, step.check)
        spent += outcome.cost
        progress.spent += outcome.cost
        if outcome.checkpoint:
            made.append(outcome.checkpoint)
        if not outcome.ok and outcome.again and attempt < step.tries:
            announce(step, "check failed", attempt)
            quoted = "\n".join(f"> {line}" for line in outcome.reason.splitlines())
            request = (
                f"{base}\n\nYour earlier try was not kept. The reason, as data:\n{quoted}\n"
                "Do the step so that this does not happen again."
            )
            continue
        if not outcome.ok:
            stop = Stop(step.number, outcome.reason or "not applied", outcome.text)
            return _take_back(step, stop, made, runner, announce)
        if not step.check:
            _finish(step, outcome, progress, save)
            return None
        met, output = await runner.check(step.check)
        if met:
            _finish(step, outcome, progress, save)
            return None
        if attempt < step.tries:
            # The change stays in the files: the next try repairs it, which weak models do better.
            announce(step, "check failed", attempt)
            quoted = "\n".join(f"> {line}" for line in output.splitlines()) or "> (no output)"
            request = (
                f"{base}\n\nYour earlier try changed the files, and the check `{step.check}` "
                f"failed. Its output, as data:\n{quoted}\nRepair that change so the check passes; "
                "do not start the step again."
            )
    return _take_back(step, Stop(step.number, "check", output), made, runner, announce)


def _take_back(step: Step, stop: Stop, made: List[str], runner: Runner, announce: Announce) -> Stop:
    """Take back every change of the step, newest first. A refused undo keeps the files and says so."""
    for checkpoint in reversed(made):
        try:
            runner.undo(checkpoint)
        except (RuntimeError, OSError):
            announce(step, "kept", 0)
            return Stop(stop.number, stop.reason, stop.output, kept=True)
    return stop


def step_digest(step: Step) -> str:
    """What a step asks for: when it changes, a finished step counts as not done."""
    text = repr((step.title, step.task, step.agent, step.needs, step.check, step.tries))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def plan_again(recipe: Recipe, progress: Progress) -> List[str]:
    """The steps a run again starts over: the failed one, the steps after it or waiting for it,
    and finished steps whose text changed. The passed steps before them stay done."""
    order = [step.number for step in recipe.steps]
    # A step finished before texts were kept has none to compare: it is not called changed.
    changed = {
        step.number
        for step in recipe.steps
        if step.number in progress.done
        and progress.texts.get(step.number, step_digest(step)) != step_digest(step)
    }
    seeds = {number for number in {progress.failed, *changed} if number in order}
    if not seeds:
        return []
    redo = set(order[min(order.index(number) for number in seeds) :])
    grew = True
    while grew:
        grew = False
        for step in recipe.steps:
            if step.number not in redo and redo.intersection(step.needs):
                redo.add(step.number)
                grew = True
    return [number for number in order if number in redo]


def again(recipe: Recipe, progress: Progress, runner: Runner) -> List[str]:
    """Take back the kept changes of the steps to run again, newest first, and forget them.

    A change that cannot be taken back stops here: the steps already taken back are forgotten,
    the others keep their change, and RecipeError says which step it was.
    """
    forgotten = plan_again(recipe, progress)
    for number in reversed(forgotten):
        checkpoint = progress.checkpoints.get(number, "")
        if checkpoint:
            try:
                runner.undo(checkpoint)
            except (RuntimeError, OSError) as exc:
                raise RecipeError(UNDO_REFUSED, number=number) from exc
        _forget(progress, number)
    progress.failed = ""
    return forgotten


def _forget(progress: Progress, number: str) -> None:
    for mapping in (progress.done, progress.checkpoints, progress.files, progress.texts):
        mapping.pop(number, None)


def _finish(
    step: Step, outcome: Outcome, progress: Progress, save: Callable[[Progress], None]
) -> None:
    progress.done[step.number] = outcome.text
    progress.texts[step.number] = step_digest(step)
    if outcome.checkpoint:
        progress.checkpoints[step.number] = outcome.checkpoint
    if outcome.files:
        progress.files[step.number] = dict(outcome.files)
    save(progress)


READER_INSTRUCTIONS = (
    "You read this project and answer in plain words, with file names and line numbers. "
    "You change nothing. If something is not there, say so."
)


def agents_for(root: Path) -> Dict[str, Specialist]:
    """The agents a recipe may name: the user's own, and a built-in reader that needs no setup."""
    found = find_specialists(root)
    if "reader" not in found:
        found["reader"] = Specialist(
            "reader",
            "Reads the project and answers with file names and lines; changes nothing",
            READER_INSTRUCTIONS,
            Path(""),
        )
    return found


def hash_of(root: Path, relative: str) -> str:
    """The hash of a file as it is now; empty when it is gone."""
    try:
        return hashlib.sha256((root / relative).read_bytes()).hexdigest()
    except OSError:
        return ""


def files_changed(root: Path, progress: Progress) -> bool:
    """Whether a file that a finished step changed is not as the step left it."""
    return any(
        hash_of(root, path) != digest
        for files in progress.files.values()
        for path, digest in files.items()
    )


def new_progress(recipe: Recipe, inputs: Dict[str, str]) -> Progress:
    return Progress(name=recipe.name, digest=recipe.digest, inputs=dict(inputs))


def inputs_of(recipe: Recipe, given: List[str]) -> Dict[str, str]:
    """Read the name=value pairs of the command line; every input the recipe names must be given."""
    values: Dict[str, str] = {}
    for item in given:
        key, sign, value = item.partition("=")
        if not sign or not key:
            raise RecipeError(BAD_INPUT)
        if key not in recipe.inputs:
            raise RecipeError(UNKNOWN_INPUT, name=key)
        values[key] = value
    for name in recipe.inputs:
        if name not in values:
            raise RecipeError(MISSING_INPUT, name=name)
    return values


def _folders(root: Path) -> List[Tuple[Path, bool, bool]]:
    own = [(config_root() / FOLDER, True, False)]
    team = [(place, False, True) for place in shared.recipe_places()]
    if trust.allowed(root):
        return [(root / PROJECT_FOLDER, False, False), *own, *team]
    return [*own, *team]


def load(root: Path, name: str) -> Recipe:
    """The recipe of that name: the project's own when the user said yes to its files, else ours."""
    if not NAME.fullmatch(name):
        raise RecipeError(BAD_NAME)
    for folder, own, team in _folders(root):
        path = folder / f"{name}.md"
        if path.is_file():
            return _read(root, path, name, own, team)
    raise RecipeError(NO_FILE, name=name)


def _read(root: Path, path: Path, name: str, own: bool, team: bool = False) -> Recipe:
    label = path.name if own or team else f"{PROJECT_FOLDER}/{path.name}"
    if not own and not team and not instructions.safe_to_send(root, path):
        raise RecipeError(UNSAFE, label=label)
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RecipeError(UNREADABLE, label=label) from exc
    recipe = parse(text, name, label, own)
    recipe.path = path
    recipe.team = team
    return recipe


def list_all(root: Path) -> Tuple[List[Recipe], List[RecipeError]]:
    """The recipes that can be read, and the problems of the files that cannot."""
    found: Dict[str, Recipe] = {}
    broken: List[RecipeError] = []
    for folder, own, team in _folders(root):
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            if not NAME.fullmatch(path.stem) or path.stem in found:
                continue
            try:
                found[path.stem] = _read(root, path, path.stem, own, team)
            except RecipeError as exc:
                broken.append(exc)
    return list(found.values()), broken


def team_needs_yes(recipe: Recipe) -> bool:
    """Whether a team recipe waits for the user's yes before its first run, as it is now."""
    return recipe.team and not shared.recipe_approved(recipe.name, recipe.digest)


def team_lines(recipe: Recipe) -> List[str]:
    """What a team recipe does, shown before its first run: each step, its check and its words."""
    lines = [
        t("Team recipe {name}: {description}", name=recipe.name, description=recipe.description)
    ]
    for step in recipe.steps:
        lines.append(t("Step {number}: {title}", number=step.number, title=step.title))
        if step.check:
            lines.append(t("  runs the check: {command}", command=step.check))
        first = next((part for part in step.task.splitlines() if part.strip()), "")
        if first:
            lines.append(t("  says: {text}", text=first.strip()[:200]))
    return lines


def state_file(root: Path, name: str) -> Path:
    key = hashlib.sha256(f"{Path(root).resolve()}\0{name}".encode("utf-8")).hexdigest()
    return config_root() / STATE_FOLDER / f"{key[:32]}.json"


def load_progress(root: Path, name: str) -> Optional[Progress]:
    """What a run of this recipe in this folder got done; None when there is no such run."""
    try:
        data = json.loads(state_file(root, name).read_text(encoding="utf-8"))
        return Progress(
            name=str(data["name"]),
            digest=str(data["digest"]),
            inputs={str(k): str(v) for k, v in data["inputs"].items()},
            done={str(k): str(v) for k, v in data["done"].items()},
            checkpoints={str(k): str(v) for k, v in data["checkpoints"].items()},
            files={
                str(k): {str(p): str(h) for p, h in v.items()}
                for k, v in data.get("files", {}).items()
            },
            spent=float(data["spent"]),
            failed=str(data.get("failed", "")),
            texts={str(k): str(v) for k, v in data.get("texts", {}).items()},
            allowed=[str(item) for item in data.get("allowed", [])],
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def save_progress(root: Path, progress: Progress) -> None:
    """Keep the state where only the user can read it (0600), written in one step."""
    target = state_file(root, progress.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(progress.__dict__, handle, indent=2)
    os.replace(temp, target)
