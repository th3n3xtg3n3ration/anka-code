// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The library against the real `anka run --events --answers`, with a scripted model: no network.
// It needs Python 3.9 or later with this checkout importable; ANKA_TEST_PYTHON names the Python.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

import { run } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const checkout = resolve(here, "..", "..", "..");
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

const ready = usable();
const skip = ready ? false : "Python with this checkout is not available";

/** A project, a scripted model's replies, and an environment in which no key is read. */
function setUp(replies) {
  const folder = mkdtempSync(join(tmpdir(), "anka-js-"));
  const project = join(folder, "project");
  mkdirSync(project);
  execFileSync("git", ["init", "-q"], { cwd: project, stdio: "ignore" });
  writeFileSync(join(project, "a.txt"), "hello\n");
  const replyFile = join(folder, "replies.json");
  writeFileSync(replyFile, JSON.stringify(replies));
  const env = {
    ...process.env,
    PYTHONPATH: checkout,
    PYTHON_KEYRING_BACKEND: "keyring.backends.null.Keyring",
    ANKA_CONFIG_DIR: join(folder, "config"),
  };
  for (const name of ["ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"]) delete env[name];
  return {
    project,
    model: `fixed:${replyFile}`,
    options: {
      command: python,
      commandArgs: ["-c", "import sys; from anka.cli.main import main; main()"],
      env,
      root: project,
      budget: 1,
    },
  };
}

test("a run answers with the scripted reply, and the result says so", { skip }, async () => {
  const { options, model } = setUp(["Hello from the scripted model."]);
  const running = run("say hi", { ...options, model });
  const types = [];
  let text = "";
  for await (const event of running.events()) {
    types.push(event.type);
    if (event.type === "message") text = event.text;
  }
  assert.equal(types[0], "start");
  assert.equal(types.at(-1), "result");
  assert.equal(text, "Hello from the scripted model.");
  assert.equal(running.taskId.length > 0, true);
  const result = await running.wait(120);
  assert.equal(result.status, "answered");
  assert.equal(result.is_error, false);
});

test("an approval question waits for answer, and the change is made after a yes", { skip }, async () => {
  const replies = [{ text: "", calls: [{ name: "write_file", arguments: { path: "b.txt", content: "new\n" } }] }, "Done."];
  const { options, model, project } = setUp(replies);
  const running = run("write b", { ...options, model, approval: "Safe" });
  let asked = 0;
  for await (const event of running.events()) {
    if (event.type === "question") {
      asked += 1;
      assert.equal(await running.answer("y"), true);
    }
  }
  assert.ok(asked >= 1, "the run asked for an approval");
  const result = await running.wait(120);
  assert.equal(result.status, "applied");
  assert.equal(readFileSync(join(project, "b.txt"), "utf8"), "new\n");
});

test("a stop ends a real run with the status stopped", { skip }, async () => {
  const { options, model } = setUp(["A reply that the stop ends before it is written."]);
  const running = run("long task", { ...options, model });
  for await (const event of running.events()) {
    if (event.type === "start") await running.stop();
  }
  assert.equal((await running.wait(120)).status, "stopped");
});
