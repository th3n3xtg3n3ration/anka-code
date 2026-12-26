# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Replay scenarios on the project's code, one clean start each; run inside the sandbox.

Usage: python runner.py SCENARIOS OUT START END. The project is the working folder. Every
scenario gets a fresh import of the project's modules, and a line "start K" before it and
"end K RESULT" after it, so that a hang shows as a start without an end. Standard library only.
"""

import json
import os
import sys
import threading
import time

from anka_codec import decode, encode, import_qualname

# On a busy computer a short call may wait long for its turn: only its own work counts at once.
PER_SCENARIO_SECONDS = 1.0
WAITING_SECONDS = 5.0
MUTATION = "<changed by the check>"


def clean_start(root):
    """Forget the project's modules, so that no state is left from the last scenario."""
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and os.path.realpath(path).startswith(root + os.sep):
            del sys.modules[name]


def mutate(value):
    """Change a returned value and what it holds one level down, as a caller might."""
    if isinstance(value, list):
        value.append(MUTATION)
    elif isinstance(value, dict):
        value[MUTATION] = MUTATION
    elif isinstance(value, set):
        value.add(MUTATION)
    if isinstance(value, dict):
        children = list(value.values())
    elif isinstance(value, (list, set)):
        children = list(value)
    else:
        children = []
    for child in children:
        if isinstance(child, (list, dict, set)):
            mutate(child)
            break


def state(slots):
    """The public attributes of every object the scenario made."""
    found = {}
    for number, obj in slots.items():
        attributes = getattr(obj, "__dict__", {})
        found[str(number)] = {
            name: encode(value)
            for name, value in sorted(attributes.items())
            if not name.startswith("_")
        }
    return found


def run_step(step, modules, slots, state_of):
    if step.get("mutate"):
        mutate(state_of["last"])
        return {"m": 1}
    module = modules[step["file"]]
    qualname = step["call"]
    try:
        target = import_qualname(module, qualname)
    except AttributeError:
        return {"absent": 1}
    args = [decode(item, lookup) for item in step["args"]]
    if step.get("make"):
        try:
            slots[step["index"]] = target(*args)
        except Exception as exc:
            return {"e": type(exc).__name__, "args": [encode(item) for item in args]}
        result = {"r": "made"}
    elif step.get("on") is not None:
        if step["on"] not in slots:
            return {"absent": 1}
        method = getattr(slots[step["on"]], qualname.rpartition(".")[2], None)
        if method is None:
            return {"absent": 1}
        result = _call(method, args, state_of)
    else:
        result = _call(target, args, state_of)
    result["args"] = [encode(item) for item in args]
    result["state"] = state(slots)
    return result


def _call(function, args, state_of):
    try:
        value = function(*args)
    except Exception as exc:  # What the code raised is the result.
        return {"e": type(exc).__name__}
    state_of["last"] = value
    return {"r": encode(value)}


def lookup(module, qualname):
    return import_qualname(module, qualname)


def run_scenario(scenario, root, modules):
    clean_start(root)
    slots = {}
    state_of = {"last": None}
    outcomes = []
    for step in scenario:
        outcomes.append(run_step(step, modules, slots, state_of))
    return outcomes


def main(argv):
    scenarios_path, out_path, start, end = argv[1], argv[2], int(argv[3]), int(argv[4])
    with open(scenarios_path, encoding="utf-8") as source:
        spec = json.load(source)
    root = os.path.realpath(os.getcwd())
    modules = spec["modules"]
    real_stdout = sys.stdout
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
    sys.path[:0] = [root]
    with open(out_path, "a", encoding="utf-8") as out:
        for index in range(start, min(end, len(spec["scenarios"]))):
            done, worked = threading.Event(), time.process_time()

            def give_up(number=index, done=done, worked=worked):
                until = time.monotonic() + WAITING_SECONDS
                while time.process_time() - worked < PER_SCENARIO_SECONDS:
                    if time.monotonic() >= until:
                        break
                    if done.wait(0.1):
                        return
                if done.is_set():
                    return
                out.write(f"hung {number}\n")
                out.flush()
                os._exit(3)

            out.write(f"start {index}\n")
            out.flush()
            threading.Thread(target=give_up, daemon=True).start()
            try:
                result = run_scenario(spec["scenarios"][index], root, modules)
            except Exception as exc:  # The code did not even import: say so, once.
                result = [{"e": type(exc).__name__}]
            done.set()
            out.write(f"end {index} {json.dumps(result)}\n")
            out.flush()
    sys.stdout = real_stdout
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
