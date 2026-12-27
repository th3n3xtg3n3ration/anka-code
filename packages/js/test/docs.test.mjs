// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Runs the JavaScript examples of docs/library.md. The program they start is the real `anka`,
// found on the PATH as a shim that gives `run` a scripted model; no network, no key.
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { test } from "node:test";

const here = dirname(fileURLToPath(import.meta.url));
const checkout = resolve(here, "..", "..", "..");
const docs = join(checkout, "docs", "library.md");
const indexJs = join(here, "..", "index.js");
const python = process.env.ANKA_TEST_PYTHON || "python3";

function usable() {
  try {
    execFileSync(python, ["-c", "import anka.cli.main"], {
      cwd: checkout,
      env: { ...process.env, PYTHONPATH: checkout },
      stdio: "ignore",
    });
    return true;
  } catch {
    return false;
  }
}

// The replies the scripted model gives each example, in the order of the examples.
const replies = [
  ["Hello from the scripted model."],
  [{ text: "", calls: [{ name: "write_file", arguments: { path: "hello.txt", content: "hi\n" } }] }, "Done."],
  ["A long reply that the stop ends before it is written."],
];
// What each example must print: its last line is the status of the run.
const expected = [["Hello from the scripted model.", "answered"], ["applied"], ["stopped"]];

function javascriptBlocks(text) {
  return [...text.matchAll(/^```js\n([\s\S]*?)^```$/gm)].map((match) => match[1]);
}

function shim(folder) {
  const bin = join(folder, "bin");
  mkdirSync(bin);
  const program = join(bin, "anka");
  writeFileSync(
    program,
    [
      `#!${python}`,
      "import os, sys",
      "args = sys.argv[1:]",
      'if args[:1] == ["run"] and "--model" not in args:',
      '    args[1:1] = ["--model", "fixed:" + os.environ["ANKA_DOCS_REPLIES"]]',
      "sys.argv = ['anka'] + args",
      "from anka.cli.main import main",
      "main()",
      "",
    ].join("\n"),
  );
  chmodSync(program, 0o755);
  return bin;
}

const ready = usable();
const skip = ready ? false : "Python with this checkout is not available";

test("the JavaScript examples of docs/library.md run and end as they say", { skip, timeout: 600_000 }, () => {
  const blocks = javascriptBlocks(readFileSync(docs, "utf8"));
  assert.equal(blocks.length, expected.length, "the examples are three; update this test with them");
  const folder = mkdtempSync(join(tmpdir(), "anka-docs-"));
  const bin = shim(folder);
  blocks.forEach((source, index) => {
    const project = join(folder, `project-${index}`);
    mkdirSync(project);
    execFileSync("git", ["init", "-q"], { cwd: project, stdio: "ignore" });
    writeFileSync(join(project, "a.txt"), "hello\n");
    const replyFile = join(folder, `replies-${index}.json`);
    writeFileSync(replyFile, JSON.stringify(replies[index]));
    const file = join(folder, `example-${index}.mjs`);
    writeFileSync(file, source.replace('"anka-code"', JSON.stringify(pathToFileURL(indexJs).href)));
    const env = {
      ...process.env,
      PATH: `${bin}:${process.env.PATH}`,
      PYTHONPATH: checkout,
      PYTHON_KEYRING_BACKEND: "keyring.backends.null.Keyring",
      ANKA_CONFIG_DIR: join(folder, `config-${index}`),
      ANKA_DOCS_REPLIES: replyFile,
    };
    for (const name of ["ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"]) delete env[name];
    const outcome = spawnSync(process.execPath, [file], { cwd: project, env, encoding: "utf8", timeout: 300_000 });
    assert.equal(outcome.status, 0, `example ${index + 1} failed: ${outcome.stderr.slice(-800)}`);
    for (const word of expected[index]) {
      assert.ok(outcome.stdout.includes(word), `example ${index + 1} should print ${word}: ${outcome.stdout}`);
    }
  });
});
