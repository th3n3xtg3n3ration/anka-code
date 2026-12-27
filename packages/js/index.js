// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Run Anka from JavaScript: a thin layer over `anka run --events --answers`, the same event lines
// as the Python library (anka/library.py) gives. Each step is an object with a `type`; a question
// waits for `answer`; `stop` ends the run; the last event is the `result`.

import { spawn } from "node:child_process";
import readline from "node:readline";

const APPROVALS = new Set(["safe", "autonomous", "plan"]);
// The tail of what the program wrote to standard error, kept for a person to read.
const STDERR_KEEP = 4000;

export class AnkaError extends Error {
  constructor(message, code = "ANKA_ERROR") {
    super(message);
    this.name = "AnkaError";
    this.code = code;
  }
}

/** Start a run and return it at once; read its steps with `events()`. */
export function run(task, options = {}) {
  return new Run(task, options).start();
}

export class Run {
  #child = null;
  #events = [];
  #waiting = [];
  #ended = false;
  #questions = [];
  #result = null;
  #resultWaiters = [];
  #stopping = false;
  #stderr = "";

  constructor(task, options = {}) {
    if (typeof task !== "string" || !task.trim()) throw new AnkaError("The task is empty", "EMPTY_TASK");
    const budget = options.budget ?? 5;
    if (typeof budget !== "number" || !(budget > 0)) {
      throw new AnkaError("Budget must be greater than zero", "BAD_BUDGET");
    }
    const approval = options.approval ?? "Safe";
    if (!APPROVALS.has(String(approval).trim().toLowerCase())) {
      throw new AnkaError("Approval mode must be Safe, Autonomous, or Plan", "BAD_APPROVAL");
    }
    this.task = task;
    this.taskId = undefined;
    this.options = options;
    const args = ["run", "--events", "--answers", "--budget", String(budget)];
    args.push("--approval-mode", String(approval));
    if (options.root !== undefined) args.push("--root", String(options.root));
    if (options.model) args.push("--model", String(options.model));
    // The task comes after "--", so that no task can be read as an option.
    args.push("--", task);
    this.args = [...(options.commandArgs ?? []), ...args];
    this.command = options.command ?? "anka";
  }

  /** Start the program; called by `run`. */
  start() {
    if (this.#child) throw new AnkaError("The run has started already", "STARTED");
    const child = spawn(this.command, this.args, {
      stdio: ["pipe", "pipe", "pipe"],
      shell: false,
      windowsHide: true,
      env: this.options.env ?? process.env,
    });
    this.#child = child;
    child.on("error", (error) => this.#finish(this.#failure(`Anka cannot be started: ${error.code ?? error.message}`)));
    child.stdin.on("error", () => {}); // The program may end first; an answer then says false.
    child.stderr.on("data", (chunk) => {
      this.#stderr = (this.#stderr + chunk.toString("utf8")).slice(-STDERR_KEEP);
    });
    readline.createInterface({ input: child.stdout }).on("line", (line) => this.#line(line));
    child.on("close", (code) => {
      if (!this.#result) {
        this.#finish(
          this.#stopping
            ? { status: "stopped" }
            : this.#failure(`Anka ended without a result (exit ${code})`),
        );
      }
      this.#close();
    });
    return this;
  }

  /** The program's standard error so far, the tail only. It may hold text of the run. */
  get stderr() {
    return this.#stderr;
  }

  /** The steps of the run, each as it comes, until the run has ended. */
  async *events() {
    if (!this.#child) throw new AnkaError("The run has not started", "NOT_STARTED");
    for (;;) {
      if (this.#events.length) {
        yield this.#events.shift();
      } else if (this.#ended) {
        return;
      } else {
        await new Promise((resolve) => this.#waiting.push(resolve));
      }
    }
  }

  [Symbol.asyncIterator]() {
    return this.events();
  }

  /** Answer the oldest question of the agent. False when no question waits or the run is over. */
  answer(text) {
    if (!this.#questions.length || !this.#child || this.#ended || !this.#child.stdin.writable) {
      return Promise.resolve(false);
    }
    this.#questions.shift();
    const line = JSON.stringify({ type: "answer", text: String(text) }) + "\n";
    return new Promise((resolve) => this.#child.stdin.write(line, (error) => resolve(!error)));
  }

  /** Ask the run to stop; it ends at its next step with the status "stopped". */
  stop() {
    if (!this.#child || this.#ended) return Promise.resolve();
    this.#stopping = true;
    // SIGINT is the same request as Ctrl+C; Windows has no such signal, so the process is ended.
    this.#child.kill(process.platform === "win32" ? undefined : "SIGINT");
    return Promise.resolve();
  }

  /**
   * Wait for the result: the last event, without its `type`. `timeout` is in seconds; the run
   * goes on when it passes, and the promise is rejected with a TimeoutError.
   */
  wait(timeout) {
    if (!this.#child) return Promise.reject(new AnkaError("The run has not started", "NOT_STARTED"));
    if (this.#result) return Promise.resolve(this.#result);
    return new Promise((resolve, reject) => {
      const waiter = { resolve, reject, timer: undefined };
      if (timeout !== undefined) {
        waiter.timer = setTimeout(() => {
          this.#resultWaiters = this.#resultWaiters.filter((item) => item !== waiter);
          const error = new AnkaError("The run has not ended yet", "TIMEOUT");
          error.name = "TimeoutError";
          reject(error);
        }, timeout * 1000);
      }
      this.#resultWaiters.push(waiter);
    });
  }

  #line(line) {
    let event;
    try {
      event = JSON.parse(line);
    } catch {
      return; // Only event lines come on standard output; anything else is ignored.
    }
    if (!event || typeof event !== "object" || typeof event.type !== "string") return;
    if (event.type === "start") this.taskId = event.task_id;
    if (event.type === "question") this.#questions.push(event.text);
    if (event.type === "result") {
      // The program reports a stop as an interruption; the library names it as a stop.
      if (this.#stopping && event.failure === "interrupted") event = { ...event, status: "stopped" };
      this.#result = withoutType(event);
      this.#settle(this.#result);
    }
    this.#push(event);
  }

  #failure(message) {
    return { status: "failed", is_error: true, error: message };
  }

  #finish(result) {
    if (this.#result) return;
    this.#result = result;
    this.#settle(result);
    this.#push({ type: "result", ...result });
  }

  #settle(result) {
    for (const waiter of this.#resultWaiters.splice(0)) {
      clearTimeout(waiter.timer);
      waiter.resolve(result);
    }
  }

  #push(event) {
    this.#events.push(event);
    this.#wake();
  }

  #close() {
    this.#ended = true;
    this.#wake();
  }

  #wake() {
    for (const resolve of this.#waiting.splice(0)) resolve();
  }
}

function withoutType(event) {
  const { type: _type, ...rest } = event;
  return rest;
}
