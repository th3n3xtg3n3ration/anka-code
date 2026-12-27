// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// A small stand-in for the parts of the DOM that the webview scripts use, so that the scripts run
// in node. It keeps what the test needs: children, text, attributes, classes, and listeners.
// Setting innerHTML or outerHTML throws, so a test shows that no markup is ever made from text.

class FakeElement {
  constructor(tag, document) {
    this.tagName = tag.toUpperCase()
    this.ownerDocument = document
    this.children = []
    this.attributes = new Map()
    this.listeners = new Map()
    this.dataset = {}
    this.className = ''
    this.hidden = false
    this.disabled = false
    this.value = ''
    this._text = ''
    this.parent = null
    this.focused = false
  }

  get textContent() {
    return this._text + this.children.map((child) => child.textContent).join('')
  }

  set textContent(value) {
    this.children = []
    this._text = String(value)
  }

  set innerHTML(_value) {
    throw new Error('innerHTML is not used: text goes in with textContent')
  }

  set outerHTML(_value) {
    throw new Error('outerHTML is not used: text goes in with textContent')
  }

  get innerHTML() {
    throw new Error('innerHTML is not used')
  }

  append(...nodes) {
    for (const node of nodes) {
      const child = typeof node === 'string' ? this.ownerDocument.createTextNode(node) : node
      child.parent = this
      this.children.push(child)
    }
  }

  replaceChildren(...nodes) {
    for (const child of this.children) child.parent = null
    this.children = []
    this._text = ''
    this.append(...nodes)
  }

  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this)
    this.parent = null
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value))
  }

  getAttribute(name) {
    return this.attributes.get(name)
  }

  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, [])
    this.listeners.get(type).push(listener)
  }

  // What the user does: a click, a key, a submit. Returns what the listeners returned.
  dispatch(type, event = {}) {
    const details = { type, target: this, preventDefault() {}, ...event }
    for (const listener of this.listeners.get(type) || []) listener(details)
    return details
  }

  click() {
    if (this.disabled) return
    this.dispatch('click')
  }

  focus() {
    this.ownerDocument.activeElement = this
  }
}

class FakeText {
  constructor(text) {
    this.text = String(text)
    this.parent = null
  }

  get textContent() {
    return this.text
  }
}

class FakeDocument {
  constructor(ids = []) {
    this.activeElement = null
    this.listeners = new Map()
    this.byId = new Map()
    for (const id of ids) {
      const element = new FakeElement('div', this)
      element.id = id
      this.byId.set(id, element)
    }
  }

  createElement(tag) {
    return new FakeElement(tag, this)
  }

  createTextNode(text) {
    return new FakeText(text)
  }

  getElementById(id) {
    return this.byId.get(id) || null
  }

  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, [])
    this.listeners.get(type).push(listener)
  }

  dispatch(type, event = {}) {
    for (const listener of this.listeners.get(type) || []) listener({ type, preventDefault() {}, ...event })
  }
}

/** Loads a webview script with its own document and a message channel to the extension. */
function loadWebview(source, ids) {
  const document = new FakeDocument(ids)
  const posted = []
  const messages = new Map()
  const window = {
    addEventListener(type, listener) {
      messages.set(type, listener)
    },
  }
  const vscode = { postMessage: (message) => posted.push(message) }
  const acquireVsCodeApi = () => vscode
  // The script runs as the browser runs it: its globals are these, and it ends by itself.
  // eslint-disable-next-line no-new-func
  new Function('document', 'window', 'acquireVsCodeApi', source)(document, window, acquireVsCodeApi)
  return {
    document,
    posted,
    byId: (id) => document.getElementById(id),
    // The extension's message to the webview.
    send: (data) => messages.get('message')({ data }),
  }
}

module.exports = { FakeDocument, FakeElement, loadWebview }
