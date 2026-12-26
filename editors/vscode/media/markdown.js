// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// A small part of Markdown for text that nobody vouches for: it becomes a tree here, and
// elements with textContent below. Whatever is not known stays text.
const INLINE =
  /`([^`\n]{1,1000})`|\*\*([^*\n]{1,1000})\*\*|\[([^[\]\n]{1,500})\]\((https?:\/\/[^\s()]{1,1500})\)|(https?:\/\/[^\s<>"'`()[\]*]{1,1500})/gi

function parseInline(text, inBold = false) {
  const parts = []
  let done = 0
  const plain = (end) => end > done && parts.push({ type: 'text', text: text.slice(done, end) })
  for (const match of text.matchAll(INLINE)) {
    const [all, code, bold, label, target, bare] = match
    if (bold !== undefined && inBold) continue
    plain(match.index)
    done = match.index + all.length
    if (code !== undefined) parts.push({ type: 'code', text: code })
    else if (bold !== undefined) parts.push({ type: 'bold', parts: parseInline(bold, true) })
    else if (label !== undefined) parts.push({ type: 'link', text: label, url: target })
    else {
      const url = bare.replace(/[.,;:!?]+$/, '')
      parts.push({ type: 'link', text: url, url })
      done -= bare.length - url.length
    }
  }
  plain(text.length)
  return parts
}

function parseMarkdown(text) {
  const blocks = []
  const lines = String(text).split(/\r?\n/)
  const last = () => blocks[blocks.length - 1]
  let open = false // Whether the next line can belong to the last block.
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const fence = line.match(/^ {0,12}(`{3,}|~{3,})/)
    if (fence) {
      const code = []
      const isEnd = (one) => one.trim().startsWith(fence[1]) && !one.trim().slice(3).match(/[^`~]/)
      while (++i < lines.length && !isEnd(lines[i])) code.push(lines[i])
      blocks.push({ type: 'code', text: code.join('\n') })
      open = false
      continue
    }
    if (!line.trim()) {
      open = false
      continue
    }
    const heading = line.match(/^(#{1,6}) (.*)$/)
    const item = line.match(/^( {0,12})(?:[-*+]|(\d{1,6})[.)]) (.*)$/)
    if (heading) {
      blocks.push({ type: 'heading', level: heading[1].length, parts: parseInline(heading[2]) })
      open = false
    } else if (item) {
      const [, indent, number, rest] = item
      if (last()?.type !== 'list') blocks.push({ type: 'list', items: [] })
      const level = Math.min(3, Math.floor(indent.length / 2))
      last().items.push({ level, number: number ? Number(number) : null, source: rest })
      open = true
    } else if (line.startsWith('|')) {
      if (!open || last().type !== 'code') blocks.push({ type: 'code', text: line })
      else last().text += `\n${line}`
      open = true
    } else if (open && last().type === 'list') {
      last().items[last().items.length - 1].source += `\n${line.trim()}`
    } else if (open && last().type === 'text') last().source += `\n${line}`
    else {
      blocks.push({ type: 'text', source: line })
      open = true
    }
  }
  const finish = ({ source, ...rest }) =>
    source === undefined ? rest : { ...rest, parts: parseInline(source) }
  return blocks.map((block) =>
    block.type === 'list' ? { type: 'list', items: block.items.map(finish) } : finish(block),
  )
}

// Put the text into an element. onLink gets the address; nothing here can be followed by itself.
function renderMarkdown(target, text, onLink) {
  const make = (tag, content) => {
    const element = target.ownerDocument.createElement(tag)
    if (content !== undefined) element.textContent = content
    return element
  }
  const fill = (element, parts) => {
    for (const part of parts) {
      if (part.type === 'text') element.append(part.text)
      else if (part.type === 'code') element.append(make('code', part.text))
      else if (part.type === 'bold') element.append(fill(make('strong'), part.parts))
      else {
        const link = make('button', part.text)
        link.className = 'link'
        link.title = part.url // The text can claim to lead elsewhere.
        link.setAttribute('role', 'link')
        link.addEventListener('click', () => onLink(part.url))
        element.append(link)
      }
    }
    return element
  }
  for (const block of parseMarkdown(text)) {
    if (block.type === 'code') {
      const pre = make('pre')
      pre.append(make('code', block.text))
      target.append(pre)
    } else if (block.type === 'heading') {
      target.append(fill(make(`h${Math.min(6, block.level + 2)}`), block.parts))
    } else if (block.type === 'list') {
      const list = make(block.items[0].number === null ? 'ul' : 'ol')
      for (const { level, number, parts } of block.items) {
        const item = fill(make('li'), parts)
        item.className = `level${level} ${number === null ? 'point' : 'number'}`
        if (number !== null) item.value = number
        list.append(item)
      }
      target.append(list)
    } else target.append(fill(make('p'), block.parts))
  }
}

if (typeof module !== 'undefined') module.exports = { parseMarkdown, renderMarkdown }
