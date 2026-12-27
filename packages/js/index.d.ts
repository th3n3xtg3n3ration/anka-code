// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT

/** One step of a run, as `anka run --events` writes it; `type` says which. */
export interface AnkaEvent {
  type: string;
  [field: string]: unknown;
}

/** The last event of a run, without its `type`: the outcome, as `anka run --json` gives it. */
export interface AnkaResult {
  status: string;
  succeeded?: boolean;
  is_error?: boolean;
  exit_code?: number;
  error?: string;
  [field: string]: unknown;
}

export interface RunOptions {
  /** Max budget in USD; default 5. */
  budget?: number;
  /** Safe, Autonomous or Plan; default Safe. */
  approval?: "Safe" | "Autonomous" | "Plan" | "safe" | "autonomous" | "plan";
  /** The project folder; default the current directory. */
  root?: string;
  /** A model ID for this run, as `anka run --model`. */
  model?: string;
  /** The program to start; default "anka". It is started without a shell. */
  command?: string;
  /** Arguments before the run's own, for a program started through another one. */
  commandArgs?: string[];
  /** The environment of the program; default this process's. */
  env?: NodeJS.ProcessEnv;
}

export class AnkaError extends Error {
  code: string;
  constructor(message: string, code?: string);
}

export class Run implements AsyncIterable<AnkaEvent> {
  constructor(task: string, options?: RunOptions);
  /** Set when the `start` event has come. */
  readonly taskId: string | undefined;
  /** The standard error of the program so far, its tail only; it may hold text of the run. */
  readonly stderr: string;
  /** Start the program. `run` calls this for you. */
  start(): this;
  /** Each step as it comes, until the run has ended. */
  events(): AsyncGenerator<AnkaEvent, void, undefined>;
  [Symbol.asyncIterator](): AsyncGenerator<AnkaEvent, void, undefined>;
  /** Answer the oldest question of the agent; false when none waits. */
  answer(text: string): Promise<boolean>;
  /** Ask the run to stop; it ends with the status "stopped". */
  stop(): Promise<void>;
  /** The result. `timeout` is in seconds; past it the promise rejects, and the run goes on. */
  wait(timeout?: number): Promise<AnkaResult>;
}

/** Start a run and return it at once. */
export function run(task: string, options?: RunOptions): Run;
