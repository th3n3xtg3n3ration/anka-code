# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Kill an unattended `anka work` at seeded random moments and check that the task still ends right.

A scripted model answers on localhost (Ollama's wire format), so no real provider is called.
The worker is a real `anka work` process with its own config folder in a temporary folder.
Each kill is a SIGKILL of that one process, by the pid this script started.

    python tools/kill_try.py --seeds 0-19 --kills 10 --jobs 4
    python tools/kill_try.py --seeds 7 --kills 10 --verbose
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anka.kernel.store import TaskStore  # noqa: E402

ORIGINAL = {
    "calc.py": "def add(a, b):\n    return 0\n",
    "greet.py": 'def greet(name):\n    return "Hi " + name\n',
    "test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
}
EXPECTED = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "greet.py": 'def greet(name):\n    return "Hello " + name\n',
    "test_calc.py": ORIGINAL["test_calc.py"],
    "notes.txt": "greet and add were changed\nchecked by the tests\n",
}
TASK = (
    "Make add return a plus b, make greet say Hello, and write notes.txt about the change. "
    "Check it with the tests."
)
# One tool call per step; the model answers with text after the last one. A wrong edit comes
# early on purpose, so that the tests catch it and a later step repairs it.
SCRIPT: List[Tuple[str, Dict[str, str]]] = [
    ("read_file", {"path": "calc.py"}),
    ("read_file", {"path": "test_calc.py"}),
    ("read_file", {"path": "greet.py"}),
    ("edit_file", {"path": "calc.py", "old_text": "return 0", "new_text": "return a - b"}),
    ("edit_file", {"path": "greet.py", "old_text": '"Hi "', "new_text": '"Hello "'}),
    ("write_file", {"path": "notes.txt", "content": "greet and add were changed\n"}),
    ("read_file", {"path": "calc.py"}),
    ("edit_file", {"path": "calc.py", "old_text": "a - b", "new_text": "a + b"}),
    ("read_file", {"path": "notes.txt"}),
    ("read_file", {"path": "greet.py"}),
    ("write_file", {"path": "notes.txt", "content": EXPECTED["notes.txt"]}),
    ("read_file", {"path": "test_calc.py"}),
    ("read_file", {"path": "calc.py"}),
]
FINAL_TEXT = "Done: add returns a + b, greet says Hello, notes.txt is written."
# The quick version (for the test suite): the code is right already, so the tests pass at once
# and no behaviour is replayed; one file is written, and the run is short.
QUICK_ORIGINAL = {"calc.py": EXPECTED["calc.py"], "greet.py": ORIGINAL["greet.py"]}
QUICK_EXPECTED = {**QUICK_ORIGINAL, "notes.txt": "checked by the tests\n"}
QUICK_SCRIPT: List[Tuple[str, Dict[str, str]]] = [
    ("write_file", {"path": "notes.txt", "content": "checked by the tests\n"}),
]


class ScriptedOllama(ThreadingHTTPServer):
    """Answers /api/tags and /api/chat; the answer depends only on the request, never on memory."""

    daemon_threads = True
    script: List[Tuple[str, Dict[str, str]]] = SCRIPT


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args: Any) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        self._json({"models": [{"name": "scripted", "capabilities": ["completion", "tools"]}]})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        chunks = [reply_for(body, self.server.script)]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        data = "".join(json.dumps(chunk) + "\n" for chunk in chunks).encode("utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj: Dict[str, Any]) -> None:
        data = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def reply_for(body: Dict[str, Any], script: List[Tuple[str, Dict[str, str]]]) -> Dict[str, Any]:
    """The next chunk of the answer; step n is the n-th tool call already in the conversation."""
    steps = sum(1 for item in body.get("messages", []) if item.get("tool_calls"))
    if steps < len(script):
        name, arguments = script[steps]
        message: Dict[str, Any] = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": name, "arguments": arguments}}],
        }
    else:
        message = {"role": "assistant", "content": FINAL_TEXT}
    return {
        "model": "scripted",
        "message": message,
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 10,
        "eval_count": 5,
    }


def start_model(script: List[Tuple[str, Dict[str, str]]] = SCRIPT) -> Tuple[ScriptedOllama, str]:
    server = ScriptedOllama(("127.0.0.1", 0), Handler)
    server.script = script
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def worker_env(config: Path, host: str) -> Dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.endswith("_API_KEY")}
    env.update(
        PYTHONPATH=str(ROOT),
        ANKA_CONFIG_DIR=str(config),
        OLLAMA_HOST=host,
        ANKA_MODEL="ollama/scripted",
        ANKA_LANG="en",
        ANKA_NO_UPDATE_CHECK="1",
        PYTHONUNBUFFERED="1",
        # Never the keys of the person at this computer.
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    )
    if os.name == "posix":
        # Only this interpreter's tools: a language server found on PATH would start and stop.
        env["PATH"] = f"{Path(sys.executable).parent}:/usr/bin:/bin"
    return env


def anka(args: List[str], project: Path, config: Path, host: str) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "anka.cli.main", *args]
    return subprocess.run(
        command,
        cwd=project,
        env=worker_env(config, host),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def make_project(folder: Path, quick: bool = False) -> Path:
    project = folder / "project"
    project.mkdir(parents=True)
    for name, text in (QUICK_ORIGINAL if quick else ORIGINAL).items():
        (project / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    return project


def snapshot(project: Path) -> Dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(project.iterdir())
        if path.is_file() and path.name != ".git" and not path.name.startswith(".")
    }


def queue_states(config: Path) -> Dict[str, int]:
    database = config / "tasks.db"
    if not database.is_file():
        return {}
    # Not "ro": after a kill the first one to open the file has to finish the journal, which writes.
    connection = sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True, timeout=5)
    try:
        rows = connection.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
    finally:
        connection.close()
    return dict(rows)


# Where the worker can be stopped in the middle of applying a change: before or after the
# n-th file write, the n-th manifest save, or before the task is marked as done.
PHASES = ["put-before", "put-after", "save-before", "finish-before"]
PHASE_LIMITS = {"put-before": 4, "put-after": 4, "save-before": 8, "finish-before": 1}
QUICK_PHASE_LIMITS = {"put-before": 1, "put-after": 1, "save-before": 1, "finish-before": 1}
PHASE_SHARE = 0.6
TWIN_SHARE = 0.2


def as_worker(spec: str, extra: List[str]) -> int:
    """Run `anka work` that SIGKILLs itself at the given point of the apply."""
    import signal

    from anka.execution import checkpoint as checkpoint_module
    from anka.kernel import store as store_module

    kind, number = spec.split(":")
    target = int(number)
    seen = {"count": 0}

    def die() -> None:
        import os

        os.kill(os.getpid(), signal.SIGKILL)

    def count() -> bool:
        seen["count"] += 1
        return seen["count"] == target

    owner, name, before = {
        "put-before": (checkpoint_module.RollingCheckpoint, "_put", True),
        "put-after": (checkpoint_module.RollingCheckpoint, "_put", False),
        "save-before": (checkpoint_module.RollingCheckpoint, "save", True),
        "finish-before": (store_module.TaskStore, "finish", True),
    }[kind]
    original = getattr(owner, name)

    def wrapper(*args: Any, **options: Any) -> Any:
        if count():
            if before:
                die()
            result = original(*args, **options)
            die()
            return result
        return original(*args, **options)

    setattr(owner, name, wrapper)
    from anka.cli.main import app

    sys.argv = ["anka", "work", *extra]
    app(prog_name="anka")
    return 0


def run_seed(
    seed: int, kills: int, verbose: bool, folder: Optional[Path] = None, quick: bool = False
) -> Dict[str, Any]:
    """Run one task with ``kills`` kills; return what happened and whether it ended right."""
    began = time.monotonic()
    rng = random.Random(seed)
    work = folder or Path(tempfile.mkdtemp(prefix=f"kill-{seed}-"))
    expected = QUICK_EXPECTED if quick else EXPECTED
    # No test file in the quick project, so no test run: that is what makes it short.
    worker_args = ["work", "--allow-untested"] if quick else ["work"]
    server, host = start_model(QUICK_SCRIPT if quick else SCRIPT)
    project = make_project(work, quick)
    config = work / "config"
    config.mkdir(parents=True, exist_ok=True)
    before = snapshot(project)
    moments: List[float] = []
    states: List[Dict[str, int]] = []
    report: Dict[str, Any] = {"seed": seed, "moments": moments, "states": states}
    try:
        # The same queue row `anka queue add` writes, without a process of its own.
        TaskStore(config / "tasks.db").submit(project, TASK, 1.0)
        for _ in range(kills):
            if rng.random() < PHASE_SHARE and os.name == "posix":  # SIGKILL is POSIX only.
                # The worker kills itself at a point of the apply; no waiting, no guessing.
                moment = rng.choice(PHASES)
                limits = QUICK_PHASE_LIMITS if quick else PHASE_LIMITS
                moment = f"{moment}:{rng.randint(1, limits[moment])}"
                command = [sys.executable, str(Path(__file__).resolve()), "--as-worker", moment]
                command += worker_args[1:]
            else:
                # The quick run is short: a kill early on is still a kill during the work.
                moment = round(rng.uniform(0.05, 0.5) if quick else rng.uniform(0.2, 3.0), 2)
                command = [sys.executable, "-m", "anka.cli.main", *worker_args]
            moments.append(moment)
            # Sometimes a second worker starts at the same moment and must not run the task too.
            twin = isinstance(moment, float) and rng.random() < TWIN_SHARE and not quick
            if twin:
                moments[-1] = f"{moment}+twin"
            proc = subprocess.Popen(
                command,
                cwd=project,
                env=worker_env(config, host),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            other = None
            if twin:
                other = subprocess.Popen(
                    command,
                    cwd=project,
                    env=worker_env(config, host),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            if isinstance(moment, float):
                time.sleep(moment)
                if proc.poll() is None:
                    proc.kill()  # SIGKILL on POSIX; this is the pid this script started.
            proc.wait(timeout=120)
            report.setdefault("exits", []).append(proc.returncode)
            if other is not None:
                other.wait(timeout=120)
                report.setdefault("twin_exits", []).append(other.returncode)
            states.append(queue_states(config))
            if verbose:
                print(
                    f"seed {seed} kill {moment} -> {states[-1]} at {time.monotonic() - began:.1f}s",
                    flush=True,
                )
        final = anka(worker_args, project, config, host)
        states.append(queue_states(config))
        report["final_exit"] = final.returncode
        report["final_output"] = (final.stdout + final.stderr)[-400:]
        result = snapshot(project)
        report["ok_content"] = _matches(result, expected)
        report["result"] = {key: value for key, value in result.items() if key in expected}
        if verbose:
            print(f"seed {seed} final run done at {time.monotonic() - began:.1f}s", flush=True)
        if quick:  # What `anka undo` does, without a process of its own.
            undo_error = _undo_in_process(project, config)
            report["undo_exit"] = 0 if undo_error is None else 1
            report["undo_error"] = undo_error
        else:
            undo = anka(["undo"], project, config, host)
            report["undo_exit"] = undo.returncode
        report["ok_undo"] = snapshot(project) == before
        report["ok"] = bool(report["ok_content"] and report["ok_undo"])
        return report
    finally:
        server.shutdown()
        if folder is None:
            shutil.rmtree(work, ignore_errors=True)


def _undo_in_process(project: Path, config: Path) -> Optional[str]:
    from anka.execution.checkpoint import CheckpointStore

    try:
        CheckpointStore(project, config / "checkpoints").undo()
    except RuntimeError as exc:
        return str(exc)
    return None


def _matches(result: Dict[str, str], expected: Dict[str, str]) -> bool:
    return result == expected


def parse_seeds(text: str) -> List[int]:
    if "-" in text:
        low, high = text.split("-", 1)
        return list(range(int(low), int(high) + 1))
    return [int(part) for part in text.split(",")]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seeds", default="0-19")
    parser.add_argument("--kills", type=int, default=10)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--quick", action="store_true", help="a short task, for the test suite")
    options = parser.parse_args(argv)
    seeds = parse_seeds(options.seeds)
    with ThreadPoolExecutor(max_workers=min(options.jobs, 4)) as pool:
        reports = list(
            pool.map(
                lambda seed: run_seed(seed, options.kills, options.verbose, quick=options.quick),
                seeds,
            )
        )
    failed = [report["seed"] for report in reports if not report["ok"]]
    for report in reports:
        print(json.dumps(report, ensure_ascii=False))
    print(f"{len(reports) - len(failed)}/{len(reports)} seeds ended right; failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--as-worker":
        sys.exit(as_worker(sys.argv[2], sys.argv[3:]))
    sys.exit(main())
