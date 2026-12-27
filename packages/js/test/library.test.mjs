// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The library against a stand-in program: the same event lines, no model and no network.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

import { AnkaError, run } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const standIn = join(here, "stand_in.mjs");
const options = (extra = {}) => ({ command: process.execPath, commandArgs: [standIn], ...extra });

async function collect(iterable) {
  const found = [];
  for await (const event of iterable) found.push(event);
  return found;
}

test("events come in order, the last is the result, and taskId is set", async () => {
  const running = run("echo", options());
  const events = await collect(running.events());
  assert.deepEqual(
    events.map((event) => event.type),
    ["start", "message", "result"],
  );
  assert.equal(running.taskId, "stand-in-1");
  const result = await running.wait();
  assert.equal(result.status, "done");
  assert.equal(result.type, undefined);
});

test("the task comes after -- and the options are the command's", async () => {
  const running = run("--help", options({ budget: 2, approval: "Plan", root: "/tmp", model: "m1" }));
  const [, message] = await collect(running.events());
  const args = JSON.parse(message.text);
  assert.deepEqual(args.slice(0, 4), ["run", "--events", "--answers", "--budget"]);
  assert.equal(args[args.indexOf("--approval-mode") + 1], "Plan");
  assert.equal(args[args.indexOf("--model") + 1], "m1");
  assert.equal(args.at(-2), "--");
  assert.equal(args.at(-1), "--help");
  await running.wait();
});

test("a question waits for answer, and answer says false when none waits", async () => {
  const running = run("ask", options());
  assert.equal(await running.answer("too early"), false);
  const seen = [];
  for await (const event of running.events()) {
    seen.push(event);
    if (event.type === "question") {
      assert.equal(event.text, "Apply the change?");
      assert.equal(await running.answer("yes"), true);
      assert.equal(await running.answer("again"), false);
    }
  }
  assert.ok(seen.some((event) => event.type === "message" && event.text === "answer: yes"));
  assert.equal((await running.wait()).status, "done");
});

test("stop ends the run with the status stopped", async () => {
  const running = run("slow", options());
  for await (const event of running.events()) {
    if (event.type === "start") await running.stop();
  }
  assert.equal((await running.wait()).status, "stopped");
});

test("a wait with a timeout rejects, and the run goes on until stopped", async () => {
  const running = run("slow", options());
  await assert.rejects(running.wait(0.2), (error) => error.name === "TimeoutError");
  await running.stop();
  assert.equal((await running.wait(10)).status, "stopped");
});

test("a program that ends without a result is failed, and its error keeps no secret", async () => {
  const running = run("crash", options());
  const result = await running.wait(10);
  assert.equal(result.status, "failed");
  assert.equal(result.is_error, true);
  assert.match(running.stderr, /OPENROUTER_API_KEY/);
  assert.doesNotMatch(result.error, /sk-secret-value|OPENROUTER/);
});

test("a line that is not an event is ignored", async () => {
  const running = run("garbage", options());
  const events = await collect(running.events());
  assert.deepEqual(
    events.map((event) => event.type),
    ["start", "result"],
  );
});

test("a program that cannot be started gives a failed result, not a crash", async () => {
  const running = run("task", { command: "anka-that-is-not-installed-xyz" });
  const result = await running.wait(10);
  assert.equal(result.status, "failed");
  assert.match(result.error, /cannot be started/);
});

test("late readers get every event", async () => {
  const running = run("echo", options());
  await running.wait(10);
  const events = await collect(running.events());
  assert.deepEqual(
    events.map((event) => event.type),
    ["start", "message", "result"],
  );
});

test("bad options are refused before anything starts", () => {
  assert.throws(() => run("  "), (error) => error instanceof AnkaError && error.code === "EMPTY_TASK");
  assert.throws(() => run("x", { budget: 0 }), { code: "BAD_BUDGET" });
  assert.throws(() => run("x", { approval: "always" }), { code: "BAD_APPROVAL" });
});
