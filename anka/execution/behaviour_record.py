# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Write the calls of changed functions and methods that the tests make, with plain arguments.

A pytest plugin, copied into the folder of the run beside anka_codec.py; it is not imported by
Anka. Each call is one line of calls.jsonl: where it is, its name, the instance it belongs to,
and the positional arguments as they were at the call.
"""

import json
import os
import sys
import threading

from anka_codec import encode, plain

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "files.json"), encoding="utf-8") as source:
    WANTED = {real: relative for real, relative in json.load(source).items()}
OUT = os.open(os.path.join(HERE, "calls.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
MAX_CALLS = 3_000
KNOWN = {}
INSTANCES = {}
KEEP = []
COUNT = [0]


def owner_of(code, owner):
    """The class that defines the method whose code this is, or None if it is not one."""
    for klass in type(owner).__mro__:
        if getattr(klass.__dict__.get(code.co_name), "__code__", None) is code:
            return klass.__qualname__
    return None


def describe(frame):
    code = frame.f_code
    path = KNOWN.get(code.co_filename)
    if path is None:
        real = os.path.realpath(code.co_filename)
        path = KNOWN[code.co_filename] = WANTED.get(real, "")
    if not path:
        return None
    names = code.co_varnames[: code.co_argcount]
    owner = None
    if names and names[0] in ("self", "cls") and names[0] in frame.f_locals:
        owner = frame.f_locals[names[0]]
    if owner is not None and not isinstance(owner, type):
        defined = owner_of(code, owner)
        if defined is None:
            return None
        return path, defined, code.co_name, owner, code.co_name == "__init__", names[1:]
    if (
        code.co_name in frame.f_globals
        and getattr(frame.f_globals[code.co_name], "__code__", None) is code
    ):
        return path, None, code.co_name, None, False, names
    return None


def hook(frame, event, _argument):
    if event != "call" or COUNT[0] >= MAX_CALLS:
        return
    found = describe(frame)
    if found is None:
        return
    path, defined, name, owner, make, params = found
    values = [frame.f_locals.get(item) for item in params]
    if not all(plain(value) for value in values):
        return
    number = None
    if owner is not None:
        number = INSTANCES.get(id(owner))
        if number is None or make:
            number = INSTANCES[id(owner)] = len(INSTANCES) + 1
            KEEP.append(owner)
    COUNT[0] += 1
    line = {
        "f": path,
        "n": name,
        "c": defined,
        "s": number,
        "m": make,
        "a": [encode(value) for value in values],
        "p": list(params),
    }
    os.write(OUT, (json.dumps(line) + "\n").encode())
    if COUNT[0] >= MAX_CALLS:
        sys.setprofile(None)


sys.setprofile(hook)
threading.setprofile(hook)
