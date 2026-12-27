// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Stands in for `anka run --events --answers`: the same event lines, driven by the task text.
import readline from "node:readline";

const args = process.argv.slice(2);
const task = args.at(-1);
const emit = (event) => process.stdout.write(JSON.stringify(event) + "\n");
const done = { type: "result", status: "done", succeeded: true, exit_code: 0, is_error: false };

emit({ type: "start", task_id: "stand-in-1", workspace: process.cwd() });
// A task that begins with "--" is still a task: the stand-in reports its arguments for it too.
if (task === "echo" || task.startsWith("--")) {
  emit({ type: "message", text: JSON.stringify(args) });
  emit(done);
} else if (task === "ask") {
  const lines = readline.createInterface({ input: process.stdin });
  emit({ type: "question", text: "Apply the change?" });
  lines.on("line", (line) => {
    const found = JSON.parse(line);
    emit({ type: "message", text: `answer: ${found.text}` });
    emit(done);
    process.exit(0);
  });
} else if (task === "slow") {
  process.on("SIGINT", () => {
    emit({ type: "result", status: "stopped", succeeded: false, exit_code: 1, is_error: true });
    process.exit(1);
  });
  setInterval(() => {}, 1000);
} else if (task === "garbage") {
  process.stdout.write("this is not an event\n");
  emit(done);
} else if (task === "crash") {
  process.stderr.write("failed with OPENROUTER_API_KEY=sk-secret-value\n");
  process.exit(2);
} else {
  emit(done);
}
