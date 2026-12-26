import importlib.util
import json
import sys
from pathlib import Path

from anka.execution.changes import FileChange
from anka.execution.isolation import run_isolated
from anka.execution.untested import LineTrace

ROOT = Path(__file__).resolve().parent.parent.parent


def test_kill(tmp_path):
    spec = importlib.util.spec_from_file_location("kill_try", ROOT / "tools" / "kill_try.py")
    kill_try = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kill_try)
    report = kill_try.run_seed(1, 3, False, folder=tmp_path / "run", quick=True)
    print(json.dumps(report, indent=1))
    assert 0


def test_trace(tmp_path):
    scratch = tmp_path / "s"
    project = scratch / "project"
    project.mkdir(parents=True)
    (project / "m.py").write_text("def f(x):\n    if x:\n        return 1\n    return 2\n")
    (project / "test_m.py").write_text("from m import f\ndef test():\n    assert f(1) == 1\n")
    trace = LineTrace(
        scratch / "lines", project, [FileChange("m.py", b"", (project / "m.py").read_bytes())]
    )
    env = trace.environment({"PYTHONPATH": str(project)})
    r = run_isolated(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], project, scratch, 60, env
    )
    print(r.returncode, r.output)
    for item in (scratch / "lines").iterdir():
        print(item.name, item.read_text()[:600] if item.is_file() else "")
    code = "import os,sys; print(os.path.realpath('m.py')); import ntpath; print(ntpath._getfinalpathname(os.path.abspath('m.py')))"
    print(run_isolated([sys.executable, "-c", code], project, scratch, 60, env).output)
    print(trace.lines(), trace.untested())
    assert 0
