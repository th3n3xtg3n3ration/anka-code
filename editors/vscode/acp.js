// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The Agent Client Protocol over stdio, as `anka acp` speaks it: one JSON message per line.
// The client offers the agent no file, terminal or sign-in: it can only show what the agent
// sends and answer the questions it asks. Nothing here knows about VS Code.
const { spawn } = require('node:child_process')
const readline = require('node:readline')

const PROTOCOL_VERSION = 1
const MAX_LINE = 16 * 1024 * 1024 // The same limit as the server; a longer line is dropped.
const METHOD_NOT_FOUND = -32601

class AcpError extends Error {
  constructor(message, code) {
    super(message)
    this.name = 'AcpError'
    this.code = code
  }
}

class AcpClient {
  /**
   * @param {object} options
   * @param {string} options.command  The program: anka, or the path set in the settings.
   * @param {string[]} [options.args] Its arguments; ['acp'] for the server.
   * @param {string} [options.cwd]
   * @param {object} [options.env]
   * @param {(update: object) => void} [options.onUpdate] Each session/update, as sent.
   * @param {(request: object) => Promise<string>} [options.onPermission] Resolves to an option id,
   *   or '' for no clear choice, which is answered as cancelled.
   * @param {Function} [options.spawn] Replaced by tests.
   */
  constructor({ command, args = ['acp'], cwd, env, onUpdate, onPermission, spawn: start = spawn }) {
    this.command = command
    this.args = args
    this.cwd = cwd
    this.env = env
    this.onUpdate = onUpdate || (() => {})
    this.onPermission = onPermission || (async () => '')
    this.start = start
    this.next = 1
    this.pending = new Map()
    this.child = null
    this.closed = false
  }

  open() {
    if (this.child) return this
    const child = this.start(this.command, this.args, {
      cwd: this.cwd,
      env: this.env,
      stdio: ['pipe', 'pipe', 'pipe'],
      shell: false,
      windowsHide: true,
    })
    this.child = child
    child.on('error', () => this.end('The program cannot be started'))
    child.on('close', () => this.end('The program has ended'))
    child.stdin.on('error', () => this.end('The program has ended'))
    child.stderr.resume()
    readline.createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', (line) => {
      if (line.length > MAX_LINE) return
      this.receive(line)
    })
    return this
  }

  /** A request to the agent; resolves to its result, or rejects with its error. */
  request(method, params = {}) {
    if (!this.child || this.closed) return Promise.reject(new AcpError('The agent is not running'))
    const id = this.next++
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.send({ jsonrpc: '2.0', id, method, params })
    })
  }

  notify(method, params = {}) {
    if (this.child && !this.closed) this.send({ jsonrpc: '2.0', method, params })
  }

  initialize() {
    // No file system and no terminal are offered: the agent works in its own sandbox.
    return this.request('initialize', {
      protocolVersion: PROTOCOL_VERSION,
      clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false },
      clientInfo: { name: 'anka-vscode', version: '0.40' },
    })
  }

  newSession(cwd) {
    return this.request('session/new', { cwd, mcpServers: [] })
  }

  prompt(sessionId, text) {
    return this.request('session/prompt', {
      sessionId,
      prompt: [{ type: 'text', text: String(text) }],
    })
  }

  cancel(sessionId) {
    this.notify('session/cancel', { sessionId })
  }

  close() {
    this.end('closed')
    if (this.child) this.child.kill()
  }

  send(message) {
    try {
      this.child.stdin.write(`${JSON.stringify(message)}\n`)
    } catch {
      this.end('The program has ended')
    }
  }

  receive(line) {
    let message
    try {
      message = JSON.parse(line)
    } catch {
      return // Not a message: the agent's text never ends the client.
    }
    if (!message || typeof message !== 'object') return
    if (typeof message.method === 'string') {
      if (message.id === undefined) {
        if (message.method === 'session/update') this.onUpdate(message.params?.update ?? {})
        return
      }
      this.answerRequest(message)
      return
    }
    const waiting = this.pending.get(message.id)
    if (!waiting) return
    this.pending.delete(message.id)
    if (message.error) waiting.reject(new AcpError(String(message.error.message || 'Error'), message.error.code))
    else waiting.resolve(message.result)
  }

  async answerRequest(message) {
    if (message.method !== 'session/request_permission') {
      this.send({ jsonrpc: '2.0', id: message.id, error: { code: METHOD_NOT_FOUND, message: 'Method not found' } })
      return
    }
    let chosen = ''
    try {
      chosen = await this.onPermission(message.params || {})
    } catch {
      chosen = ''
    }
    const offered = (message.params?.options || []).some((option) => option.optionId === chosen)
    const outcome = offered && chosen ? { outcome: 'selected', optionId: chosen } : { outcome: 'cancelled' }
    this.send({ jsonrpc: '2.0', id: message.id, result: { outcome } })
  }

  end(reason) {
    if (this.closed) return
    this.closed = true
    for (const { reject } of this.pending.values()) reject(new AcpError(reason))
    this.pending.clear()
  }
}

module.exports = { AcpClient, AcpError, PROTOCOL_VERSION, MAX_LINE }
