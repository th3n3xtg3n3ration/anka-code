# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Checks for TypeScript and compiled JavaScript: what ran, and which tests a change concerns.

The tools themselves are not needed: what TypeScript's compiler made is part of this file, and a
stand-in answers like Jest. They were compared with the real ones by hand.
"""

import json
import os
import shutil

import pytest

from anka.execution import script_tests
from anka.execution.affected import NPM, ProjectTests
from anka.execution.boundaries import twists
from anka.execution.changes import FileChange
from anka.execution.script_runner import JEST, NODE, VITEST, find_runner
from anka.execution.source_maps import report_ranges, segments
from anka.execution.untested_ranges import lines_not_run, script_ranges
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from anka.execution.workspace_copy import link_dependencies
from tests.unit.test_agent import needs_commands

PASSED, FAILED = ValidationStatus.PASSED, ValidationStatus.FAILED
needs_node = pytest.mark.skipif(shutil.which("npm") is None, reason="no npm")

SOURCE = """export { named } from './names'

export interface Item {
  price: number
  label?: string
}

// ünï 🦅
export function total(items: Item[], rate = 1): number {
  if (items.length > 9) {
    return 0 // Why.
  }
  let sum = 0
  for (const item of items) sum += item.price * rate
  return sum
}

export const label = (item: Item): string =>
  item.label ?? 'none'
"""
# By "tsc --target es2019 --module commonjs --sourceMap", version 5.9.
COMPILED = """"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.label = exports.named = void 0;
exports.total = total;
var names_1 = require("./names");
Object.defineProperty(exports, "named", { enumerable: true, get: function () { return names_1.named; } });
// ünï 🦅
function total(items, rate = 1) {
    if (items.length > 9) {
        return 0; // Why.
    }
    let sum = 0;
    for (const item of items)
        sum += item.price * rate;
    return sum;
}
const label = (item) => { var _a; return (_a = item.label) !== null && _a !== void 0 ? _a : 'none'; };
exports.label = label;
//# sourceMappingURL=price.js.map"""
MAPPINGS = (
    ";;;AAQA,sBAOC;AAfD,iCAA+B;AAAtB,8FAAA,KAAK,OAAA;AAOd,SAAS;AACT,SAAgB,KAAK,CAAC,KAAa,EAAE,IAAI,GAAG,CAAC;IAC3C,"
    "IAAI,KAAK,CAAC,MAAM,GAAG,CAAC,EAAE,CAAC;QACrB,OAAO,CAAC,CAAA,CAAC,OAAO;IAClB,CAAC;IACD,IAAI,GAAG,GAAG,CAAC,CAAA;IACX,"
    "KAAK,MAAM,IAAI,IAAI,KAAK;QAAE,GAAG,IAAI,IAAI,CAAC,KAAK,GAAG,IAAI,CAAA;IAClD,OAAO,GAAG,CAAA;AACZ,CAAC;AAEM,"
    "MAAM,KAAK,GAAG,CAAC,IAAU,EAAU,EAAE,WAC1C,OAAA,MAAA,IAAI,CAAC,KAAK,mCAAI,MAAM,CAAA,EAAA,CAAA;AADT,QAAA,KAAK,SACI"
)


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(
            text if isinstance(text, str) else json.dumps(text), encoding="utf-8"
        )


def script(test, **scripts):
    return {"name": "shop", "scripts": {"test": test, **scripts}}


def change(path, text, before=None):
    return FileChange(path, before and before.encode(), text.encode())


async def untested(root, *changes):
    validator = WorkspaceValidator(root)
    report = await validator.validate_async(changes)
    assert report.status is PASSED, report.output
    return await validator.untested_async(changes, report)


# What ran ---------------------------------------------------------------


def compiled(root, contents):
    source_map = {"version": 3, "sources": ["../price.ts"], "mappings": MAPPINGS}
    if contents is not None:
        source_map["sourcesContent"] = [contents]
    write(
        root,
        {
            "package.json": script("node --test dist/price.test.js"),
            "dist/names.js": "exports.named = 1\n",
            "dist/price.js": COMPILED,
            "dist/price.js.map": source_map,
            "dist/price.test.js": "require('node:test')('total', () => {\n"
            "  require('node:assert').equal(require('./price').total([{ price: 2 }]), 2)\n})\n",
        },
    )


@needs_commands
@needs_node
async def test_what_ran_is_carried_over_to_typescript(tmp_path):
    compiled(tmp_path, SOURCE)
    # Neither types nor the list of names, whose compiled form is a function nobody called.
    assert await untested(tmp_path, change("price.ts", SOURCE)) == {"price.ts": [11, 19]}


@needs_commands
@needs_node
@pytest.mark.parametrize("contents", [SOURCE.replace("9", "8"), None])
async def test_code_compiled_from_an_older_text_says_nothing(tmp_path, contents):
    # Without its own copy of the text, a map that is older than the source is not trusted.
    compiled(tmp_path, contents)
    assert await untested(tmp_path, change("price.ts", SOURCE)) is None


def test_places_in_a_source_map():
    assert list(segments("AAAA;;IACE,CAAC")) == [(0, 0, 0, 0, 0), (2, 4, 0, 1, 2), (2, 5, 0, 1, 3)]


def report(path, statements, branches=()):
    def place(first, start, last, end):
        return {"start": {"line": first, "column": start}, "end": {"line": last, "column": end}}

    return json.dumps(
        {
            path: {
                "statementMap": {str(n): place(*span) for n, (span, _) in enumerate(statements)},
                "s": {str(n): count for n, (_, count) in enumerate(statements)},
                "branchMap": {
                    str(n): {"type": kind, "locations": [place(*span) for span in spans]}
                    for n, (kind, spans, _) in enumerate(branches)
                },
                "b": {str(n): counts for n, (_, _, counts) in enumerate(branches)},
            }
        }
    ).encode()


def not_run(text, *parts):
    found = report_ranges(report("/a.ts", *parts), {"/a.ts": text})
    lines = range(1, text.count("\n") + 2)
    return lines_not_run(text, lines, [found["/a.ts"]], "utf-16-le") if found else None


def test_reports_of_jest_and_vitest():
    text = "if (a) {\n  b(1,\n    2)\n}\nconst c = a\n  ? d\n  : e\n"
    statements = [((1, 0, 4, 1), 1), ((2, 2, 3, None), 0), ((5, 10, 7, None), 1)]
    choice = ("cond-expr", [(6, 4, 6, None), (7, 4, 7, 5)], [1, 0])
    assert not_run(text, statements, [choice]) == [2, 3, 7]
    # A file that no test loads is not judged.
    assert not_run(text, [(span, 0) for span, _count in statements]) is None


def test_parts_that_a_compiler_adds_are_no_lines_without_tests():
    # "a?.b ?? 5" becomes "a === null ? void 0 : a.b", and so on, all at the places of "a".
    text = "return a\n  ?.b\n  ?? 5\n"
    statement = [((1, 0, 3, 6), 1)]
    skipped = ("cond-expr", [(1, 7, 2, 5), (1, 7, 2, 5)], [0, 1])
    late = ("cond-expr", [(2, 4, 2, 5), (3, 5, 3, 6)], [0, 1])
    assert not_run(text, statement, [skipped, late]) == []


def test_lists_of_names_are_never_without_tests():
    text = "export {\n  a,\n  b as c,\n} from './d'\nf()\n"
    assert not_run(text, [((1, 0, 4, 12), 1), ((3, 2, 3, 8), 0), ((5, 0, 5, 3), 1)]) == []


def node_record(folder, *scripts):
    folder.mkdir(exist_ok=True)
    result = [
        {"url": url, "functions": [{"functionName": name, "ranges": parts}]}
        for url, name, parts in scripts
    ]
    (folder / "a.json").write_text(json.dumps({"result": result}))


def test_a_file_that_ran_outside_the_report_is_not_judged_by_it_alone(tmp_path):
    text = "f()\ng()\n"
    whole = report("/a.js", [((1, 0, 1, 3), 1), ((2, 0, 2, 3), 0)])
    (tmp_path / "report.json").write_bytes(whole)

    def lines(*scripts, measured=True):
        node_record(tmp_path / "node", *scripts)
        place = tmp_path / ("report.json" if measured else "none.json")
        found = script_ranges(tmp_path / "node", {"/a.js": text}, place)
        return lines_not_run(text, [1, 2], found["/a.js"], "utf-16-le") if found else None

    def part(end, count=1):
        return [{"startOffset": 0, "endOffset": end, "count": count}]

    assert lines() == [2]
    # The tool's own processes hold the code with its counters.
    assert lines(("/a.js", "cov_1x2y", part(900))) == [2]
    # Another program ran all of it, or something unknown made from it.
    assert lines(("file:///a.js", "", part(8))) == []
    assert lines(("file:///a.js", "", part(900))) is None
    # Vitest ends its processes before Node can note anything.
    vitest = ("file:///p/node_modules/vitest/dist/cli.js", "", part(5))
    assert lines(vitest, ("file:///a.js", "", part(8)), measured=False) is None


# How tests are called ---------------------------------------------------


@pytest.mark.parametrize(
    "test, tool, options, names",
    [
        ("jest", JEST, [], []),
        ("jest --ci -c jest.json", JEST, ["--ci", "-c", "jest.json"], []),
        ("NODE_ENV=test npx jest src", JEST, [], ["src"]),
        ("cross-env A=1 vitest run", VITEST, [], ["run"]),
        ("tsc --noEmit && eslint . && vitest", VITEST, [], []),
        ("node --experimental-vm-modules node_modules/jest/bin/jest.js -i", JEST, ["-i"], []),
        (
            "node --import tsx --test 'test/*.ts'",
            NODE,
            ["--import", "tsx", "--test"],
            ["test/*.ts"],
        ),
        ("jest a && jest b", None, [], []),
        ("npm run unit", None, [], []),
        ("node check.js", None, [], []),
        ("jest | tee log", None, [], []),
        ("jest $ARGS", None, [], []),
        ("", None, [], []),
    ],
)
def test_calls_of_test_tools(tmp_path, test, tool, options, names):
    write(tmp_path, {"package.json": script(test)})
    runner = find_runner(["npm", "test", "--silent"], tmp_path)
    assert (runner and runner.tool) == tool
    if runner:
        assert (runner.options, runner.names) == (options, names)


def test_coverage_is_asked_for_only_where_it_is_installed(tmp_path):
    npm = ["npm", "test", "--silent"]
    write(tmp_path, {"package.json": script("vitest run")})
    assert find_runner(npm, tmp_path).measured(tmp_path) is None
    (tmp_path / "node_modules/@vitest/coverage-v8").mkdir(parents=True)
    command = find_runner(npm, tmp_path).measured(tmp_path)
    assert command[:4] == [*npm, "--"] and "--coverage.provider=v8" in command
    assert "--coverage" in find_runner(["npx", "jest"], tmp_path).measured(tmp_path)
    # Hidden tests would make lines look as if nothing ran them.
    write(tmp_path, {"package.json": script("jest", pretest="jest --config other.js")})
    assert find_runner(npm, tmp_path) is None


# Which tests ------------------------------------------------------------

SHOP = {
    "package.json": script("jest"),
    "src/a.ts": "export const a = 1\n",
    "src/b/index.ts": "export { a } from '../a.js'\n",
    "src/c.tsx": "import { a } from '@/b'\nexport const c = a\n",
    "src/cli.ts": "console.log(1)\n",
    "src/lonely.ts": "",
    "test/a.test.ts": "import { a } from '../src/a'\n",
    "test/b.test.ts": "import { a } from '../src/b'\n",
    "test/c.spec.tsx": "jest.mock('../src/c')\n",
    "test/cli.test.ts": "spawnSync('node', ['src/cli.ts'])\n",
    **{f"test/{n}.test.ts": "import fs from 'fs'\n" for n in range(8)},
}


def affected(root, *paths, everything=False):
    found = ProjectTests(root, {}, paths).affected(NPM, all_of_them=everything)
    return [path.partition("/")[2].partition(".")[0] for path in found]


def test_users_of_a_script_are_found_through_others(tmp_path):
    write(tmp_path, SHOP)
    for everything in (False, True):
        assert affected(tmp_path, "src/a.ts", everything=everything) == ["a", "b", "c"]
        assert affected(tmp_path, "src/c.tsx", everything=everything) == ["c"]
        assert affected(tmp_path, "src/cli.ts", everything=everything) == ["cli"]
        assert affected(tmp_path, "src/lonely.ts", everything=everything) == []
    assert affected(tmp_path, "src/lonely.ts", "src/c.tsx") == ["c"]
    # Something must use the other one, in a way that is not visible.
    assert affected(tmp_path, "src/lonely.ts", "src/c.tsx", everything=True) == []


@pytest.mark.parametrize(
    "more",
    [
        {"src/x.ts": "export const load = (n: string) => import(n)\n"},
        {"src/x.ts": "require('./' + name)\n"},
        {"src/x.ts": "import(`./${name}.js`)\n"},
        {"src/x.ts": "import { a } from '#a'\n"},
        {"src/x.ts": "import { a } from 'unknown-package'\n"},
        {"src/x.ts": "import { a } from 'shop'\n"},
        {"jest.config.js": "module.exports = { setupFiles: ['./src/c'] }\n"},
        {"package.json": script("tsc --noEmit && jest")},
        {"package.json": script("jest", pretest="npm run build")},
    ],
)
def test_no_promise_when_a_test_could_be_missing(tmp_path, more):
    write(tmp_path, {**SHOP, **more})
    assert affected(tmp_path, "src/c.tsx", everything=True) == []
    # In advance, only a failure counts, so these tests are still worth a try.
    assert affected(tmp_path, "src/c.tsx") == ["c"]


def test_a_part_of_the_project_is_no_package_from_elsewhere(tmp_path):
    write(tmp_path, {**SHOP, "src/x.ts": "import 'part'\nimport 'far'\n"})
    write(tmp_path, {"node_modules/far/index.js": "", "node_modules/part/index.js": ""})
    assert affected(tmp_path, "src/c.tsx", everything=True) == ["c"]
    shutil.rmtree(tmp_path / "node_modules/part")
    (tmp_path / "packages/part").mkdir(parents=True)
    (tmp_path / "node_modules/part").symlink_to(tmp_path / "packages/part")
    assert affected(tmp_path, "src/c.tsx", everything=True) == []


def test_only_files_that_node_would_run_are_its_tests(tmp_path, monkeypatch):
    names = ["a.test.js", "test/x.js", "test-y.mjs", "b.test.ts", "contest.js", "deep/c.test.js"]
    write(tmp_path, {name: "" for name in names})

    def tests(command):
        write(tmp_path, {"package.json": script(command)})
        return ProjectTests(tmp_path, {}, []).all[NPM]

    monkeypatch.setattr(script_tests, "_reads_types", lambda: False)
    assert tests("node --test") == {names[0], names[1], names[2], names[5]}
    monkeypatch.setattr(script_tests, "_reads_types", lambda: True)
    assert names[3] in tests("node --test")
    # In quotes, Node itself reads the pattern; the shell knows no "**".
    assert tests("node --test '**/*.test.js'") == {names[0], names[5]}
    assert tests("node --test **/*.test.js") == {names[5]}
    assert tests("node --test ./test/*") == {names[1]}


# Whole runs -------------------------------------------------------------

STAND_IN = r"""#!/usr/bin/env node
const fs = require('fs'), path = require('path')
const words = process.argv.slice(2)
const value = (name) => (words.find((word) => word.startsWith(name + '=')) || '').split('=')[1]
const broken = fs.readFileSync('src/a.ts', 'utf8').includes('bug')
const tests = fs.readdirSync('test').map((name) => path.resolve('test', name))
const place = words.indexOf('--findRelatedTests')
if (value('--coverageDirectory')) {
  const span = (line) => ({ start: { line, column: 0 }, end: { line, column: null } })
  fs.mkdirSync(value('--coverageDirectory'), { recursive: true })
  fs.writeFileSync(path.join(value('--coverageDirectory'), 'coverage-final.json'), JSON.stringify({
    [path.resolve('src/a.ts')]: { statementMap: { 0: span(1), 1: span(2) }, s: { 0: 1, 1: 0 } },
  }))
}
let ran = tests
if (place >= 0) {
  const names = words.slice(place + 1).map((word) => path.parse(word).name)
  ran = tests.filter((test) => names.some((name) => fs.readFileSync(test, 'utf8')
    .includes(`/${name}'`)))
  if (fs.existsSync('blind')) ran = ran.slice(1)
  fs.writeFileSync(value('--outputFile'), JSON.stringify({
    numFailedTests: broken ? 1 : 0, numPassedTests: broken ? 0 : ran.length,
    testResults: ran.map((name) => ({ name, status: broken ? 'failed' : 'passed' })),
  }))
}
console.log(`ran ${ran.length}`)
process.exit(broken ? 1 : 0)
"""


@pytest.fixture
def jest(tmp_path):
    root = tmp_path / "project"
    write(root, {**SHOP, "node_modules/.bin/jest": STAND_IN})
    write(root, {"test/b.test.ts": "import '../src/a'\n", "test/c.spec.tsx": ""})
    (root / "node_modules/.bin/jest").chmod(0o755)
    return root


@needs_commands
@needs_node
async def test_the_report_of_jest_names_new_lines(jest):
    text = "export const a = (x?: number) => {\n  return x\n}\n"
    assert await untested(jest, change("src/a.ts", text)) == {"src/a.ts": [2]}


@needs_commands
@needs_node
async def test_jest_runs_only_related_tests_after_a_save(jest):
    validator = WorkspaceValidator(jest)
    report = await validator.current_async(["src/a.ts"])
    assert (report.status, report.affected_only) == (PASSED, True)
    assert report.commands == ["jest on 2 affected test files"] and "ran 2" in report.output
    # It leaves out a test that uses the file, so that the others pass proves nothing.
    write(jest, {"blind": ""})
    assert await validator.current_async(["src/a.ts"]) is None
    for paths in (["src/a.ts", "data.json"], ["src/gone.ts"], ["package.json"], ["shop.py"]):
        assert await validator.current_async(paths) is None
    write(jest, {"src/a.ts": "bug\n"})
    report = await validator.current_async(["src/a.ts"])
    assert report.status is FAILED and report.affected_only


@needs_commands
@needs_node
async def test_related_tests_run_first_and_never_decide_alone(jest):
    validator = WorkspaceValidator(jest)
    validator._seconds[NPM] = 100.0
    before = (jest / "src/a.ts").read_text(encoding="utf-8")
    report = await validator.validate_async([change("src/a.ts", "bug\n", before)])
    assert report.status is FAILED and report.commands == ["jest on 2 affected test files"]
    report = await validator.validate_async([change("src/a.ts", before + "\n", before)])
    assert report.status is PASSED and report.commands == ["npm test"]
    assert "ran 12" in report.output


@needs_commands
@needs_node
async def test_node_runs_only_affected_tests(tmp_path):
    test = "const assert = require('node:assert')\nrequire('node:test')('it', () => %s)\n"
    write(
        tmp_path,
        {
            "package.json": script("node --test 'test/*.test.js'"),
            "a.js": "exports.a = 1\n",
            "test/a.test.js": test % "assert.equal(require('../a').a, 1)",
            "test/b.test.js": test % "assert.ok(1)",
            "test/c.test.js": test % "assert.ok(1)",
        },
    )
    validator = WorkspaceValidator(tmp_path)
    report = await validator.current_async(["a.js"])
    assert report.status is PASSED and report.commands == ["node --test on 1 affected test file"]
    write(tmp_path, {"a.js": "exports.a = 2\n"})
    report = await validator.current_async(["a.js"])
    assert report.status is FAILED and report.affected_only


@pytest.mark.skipif(os.name == "nt", reason="links to folders only")
def test_tools_can_write_next_to_the_packages(tmp_path):
    source, copy = tmp_path / "project", tmp_path / "copy"
    write(source, {"node_modules/@a/b/index.js": "x", "node_modules/.vite/old": ""})
    copy.mkdir()
    link_dependencies(source, copy)
    assert (copy / "node_modules/@a/b/index.js").read_text() == "x"
    (copy / "node_modules/.vite").mkdir()
    shutil.rmtree(copy)
    assert (source / "node_modules/@a/b/index.js").exists()
    assert [item.name for item in (source / "node_modules/.vite").iterdir()] == ["old"]


# Limits -----------------------------------------------------------------


@pytest.mark.parametrize(
    "path, text, other",
    [
        ("m.tsx", "{n > 0 && <b>x</b>}", ["{n >= 0 && <b>x</b>}", "{n > 0 || <b>x</b>}"]),
        ("m.tsx", "<A of={n || 5} />", ["<A of={n ?? 5} />"]),
        ("m.jsx", "<A on={() => n > 1} />", ["<A on={() => n >= 1} />"]),
        ("m.jsx", "<A on={() => n} > text", []),
        ("m.jsx", '<A.B id="x" on > text', []),
        ("m.tsx", "const x: Map<\n  A,\n  B\n> = y", []),
        ("m.tsx", "const f = <T,>(a: T) => a > b", ["const f = <T,>(a: T) => a >= b"]),
        ("m.mts", "if (a.length >= 3) b()", ["if (a.length > 3) b()"]),
    ],
)
def test_limits_among_tags_and_types(path, text, other):
    assert [twist.now for twist in twists([change(path, text)], {})] == other
