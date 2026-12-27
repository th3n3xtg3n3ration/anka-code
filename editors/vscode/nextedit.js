// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Next-edit suggestions: the rules that decide whether a suggestion may be asked for at all,
// and the timing of one at a time. Nothing here calls a model or reads the editor.

// Only a model that runs on this computer; a hosted model would send the text of the file away.
const LOCAL_PREFIX = 'ollama/'
// Files whose text must never leave the computer, by name (not by content).
const PRIVATE_NAME = /(^|[\\/])(\.env[^\\/]*|[^\\/]*\.(pem|key|p12|pfx|kdbx)|id_(rsa|ed25519|ecdsa|dsa)[^\\/]*|[^\\/]*(secret|credential|password|passwd|token|private)[^\\/]*)$/i
const PRIVATE_FOLDER = /(^|[\\/])(\.anka|\.git|\.ssh|\.aws|\.gnupg)([\\/]|$)/i

function isPrivate(file) {
  const name = String(file || '')
  return PRIVATE_NAME.test(name) || PRIVATE_FOLDER.test(name)
}

// The first answer that says no; "ok" only when every rule holds.
function suggestionAllowed({ enabled, model, file }) {
  if (enabled !== true) return { ok: false, reason: 'off' }
  if (!String(model || '').startsWith(LOCAL_PREFIX)) return { ok: false, reason: 'not a model on this computer' }
  if (isPrivate(file)) return { ok: false, reason: 'a private file' }
  return { ok: true, reason: '' }
}

// What the editor sends to `anka next-edit`: the code around the cursor and a few edits, cut to size.
const MAX_BEFORE = 4_000
const MAX_AFTER = 1_500
const MAX_RECENT = 5
const MAX_RECENT_CHARS = 300
const MAX_FILE_CHARS = 300

function requestFor({ file, before, after, recent = [], model }) {
  return JSON.stringify({
    file: String(file || '').slice(0, MAX_FILE_CHARS),
    before: String(before || '').slice(-MAX_BEFORE),
    after: String(after || '').slice(0, MAX_AFTER),
    recent: (Array.isArray(recent) ? recent : []).slice(-MAX_RECENT).map((item) => String(item).slice(0, MAX_RECENT_CHARS)),
    model: String(model || ''),
  })
}

// The text to offer, or '' for anything that is not the answer of `anka next-edit`.
function parseSuggestion(output) {
  try {
    const reply = JSON.parse(String(output || ''))
    return reply && typeof reply.text === 'string' ? reply.text : ''
  } catch {
    return ''
  }
}

module.exports = { LOCAL_PREFIX, isPrivate, parseSuggestion, requestFor, suggestionAllowed }
