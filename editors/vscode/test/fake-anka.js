#!/usr/bin/env node
// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Stands in for Anka: answers with what the test put into FAKE_ANKA.
const answer = JSON.parse(process.env.FAKE_ANKA || '{}')
process.stderr.write('● Read a.txt\n')
if (answer.log) require('node:fs').writeFileSync(answer.log, JSON.stringify(process.argv.slice(2)))
if (process.argv.at(-1) === '-') answer.outcome.text = require('node:fs').readFileSync(0, 'utf8')
if (answer.wait) setTimeout(() => {}, 60_000)
else if (answer.crash) {
  process.stderr.write('No model is set up\n')
  process.exitCode = 1
} else process.stdout.write(JSON.stringify(answer.outcome))
