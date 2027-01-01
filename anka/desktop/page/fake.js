// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Development and tests only: a stand-in for the window's API, so the page opens in a browser
// with the example data of the design and a scripted run. It is not part of the page that
// anka/desktop/page.py serves. The texts come from window.__ANKA_TEXTS__ when a harness sets it.
(() => {
  'use strict'
  const texts = window.__ANKA_TEXTS__ || {}
  // Harness only: '#leftoff' and '#rightoff' start with that side column hidden.
  try {
    localStorage.setItem('anka-left-off', location.hash.includes('leftoff') ? '1' : '0')
    if (location.hash.includes('rightoff')) localStorage.setItem('anka-right-off', '1')
    else if (location.hash.includes('righton')) localStorage.setItem('anka-right-off', '0')
    else localStorage.removeItem('anka-right-off')
  } catch { /* no storage in this browser */ }
  const shop = '/Users/example/shop'
  const blog = '/Users/example/blog'
  const copyA = '/Users/example/.local/share/anka/worktrees/calm-otter-1a2b'
  const copyB = '/Users/example/.local/share/anka/worktrees/quiet-maple-9c'
  const lines = (rows) => rows.map(([kind, old, next, text]) => ({ kind, old, new: next, text }))
  const data = {
    [shop]: {
      can_copy: true,
      stored: [{ id: 'session-eski1', title: 'Eski sepet işi', updated: '2026-12-20T10:00:00+03:00' }],
      last_change: {
        id: 'cp1',
        description: 'Sepete indirim kodu',
        files: [
          {
            path: 'shop/cart.py',
            state: 'ok',
            hunks: [
              { added: 1, removed: 1, lines: lines([['-', 15, null, '    return amount'], ['+', null, 15, '    if code is None:']]) },
            ],
          },
        ],
      },
      changes: {
        files: [
          {
            path: 'shop/cart.py',
            added: 6,
            removed: 1,
            lines: lines([
              [' ', 12, 12, 'def total(cart, code=None):'],
              [' ', 13, 13, '    amount = sum(i.price * i.count'],
              [' ', 14, 14, '                 for i in cart.items)'],
              ['-', 15, null, '    return amount'],
              ['+', null, 15, '    if code is None:'],
              ['+', null, 16, '        return amount'],
              ['+', null, 17, '    found = CODES.get(code.upper())'],
              ['+', null, 18, '    if found is None:'],
              ['+', null, 19, '        raise UnknownCode(code)'],
              ['+', null, 20, '    return found.apply(amount)'],
            ]),
          },
          {
            path: 'tests/test_codes.py',
            added: 7,
            removed: 0,
            lines: lines([
              ['+', null, 1, 'def test_code_lowers_total():'],
              ['+', null, 2, '    cart = Cart([Item(100, 2)])'],
              ['+', null, 3, '    assert total(cart, "yaz10") == 180'],
              ['+', null, 4, ''],
              ['+', null, 5, 'def test_unknown_code_is_refused():'],
              ['+', null, 6, '    with pytest.raises(UnknownCode):'],
              ['+', null, 7, '        total(Cart([]), "yok")'],
            ]),
          },
        ],
        added: 13,
        removed: 1,
      },
      specs: [
        {
          id: 'indirim-kodlari',
          title: 'İndirim kodları',
          done: 2,
          total: 5,
          requirements: '### Requirement 1: Kodlar\n\n**User Story:** Kodlar ve süreleri tek bir yerde tanımlanır.\n\n### Requirement 2: Liste\n\nSüresi geçmiş kodlar da listede görünür.\n\n### Requirement 3: Toplam\n\nKod toplamı tek bir fonksiyonda hesaplanır.\n\n### Requirement 4: Süre\n\nSüresi geçmiş bir kod girildiğinde toplam değişmez.\n\n### Requirement 5: Kutu\n\nKod kutusu sepete eklenir.\n\n### Requirement 6: Rapor\n\nKullanılan kodlar rapora yazılır.',
          design: 'Kodlar tek bir sözlükte tutulur. Bilinmeyen kod sessizce geçmez, hata verir.',
          map: {
            requirements: [
              { n: 1, text: 'Kodlar ve süreleri tek bir yerde tanımlanır.', state: 'changed', why: 'Metin değişti; bu gereksinimin görevleri eski metinle bitti.', tasks: ['1'], files: [{ path: 'shop/codes.py', added: 12, removed: 0 }], tests: ['test_codes_have_expiry'], check: null },
              { n: 2, text: 'Süresi geçmiş kodlar da listede görünür.', state: 'fails', why: 'Bir test başarısız.', tasks: [], files: [], tests: ['test_expired_codes_are_listed'], check: { result: 'fails', input: 'eski2024, bitiş 2024-12-31' } },
              { n: 3, text: 'Kod toplamı tek bir fonksiyonda hesaplanır.', state: 'proved', why: 'Özellik denetimi geçti.', tasks: ['2'], files: [{ path: 'shop/cart.py', added: 6, removed: 1 }], tests: ['test_code_lowers_total'], check: { result: 'holds', input: 'yaz10, sepet 100 TL' } },
              { n: 4, text: 'Süresi geçmiş bir kod girildiğinde toplam değişmez.', state: 'working', why: '', tasks: ['3'], files: [], tests: [], check: null },
              { n: 5, text: 'Kod kutusu sepete eklenir.', state: 'working', why: '', tasks: ['4'], files: [], tests: [], check: null },
              { n: 6, text: 'Kullanılan kodlar rapora yazılır.', state: 'open', why: '', tasks: ['5'], files: [], tests: [], check: null },
            ],
            tasks: [],
            waves: [['1', '2'], ['3', '4'], ['5']],
            gaps: [
              { requirement: 6, kind: 'unclear', text: 'Kullanılan kodlar: sipariş raporu mu, kod raporu mu?' },
              { requirement: null, kind: 'missing', text: 'Aynı kod ikinci kez girilirse sepet değişmez.' },
            ],
            comments: [],
          },
          tasks: [
            { n: '1', text: 'Kodları ve süreleri tanımla', requirement: 1, needs: [], wave: 1, state: 'changed', files: [{ path: 'shop/codes.py', added: 12, removed: 0 }], tests: ['test_codes_have_expiry'], checkpoint: 'cp-1', added: 12, removed: 0 },
            { n: '2', text: 'Kodu toplama uygula', requirement: 3, needs: [], wave: 1, state: 'done', files: [{ path: 'shop/cart.py', added: 6, removed: 1 }], tests: ['test_code_lowers_total'], checkpoint: 'cp-2', added: 6, removed: 1 },
            { n: '3', text: 'Süresi geçen kodu söyle', requirement: 4, needs: ['1'], wave: 2, state: 'running', last_step: 'Testi yazıyor: test_expired_codes_are_said', files: [], tests: [], checkpoint: null, added: 0, removed: 0 },
            { n: '4', text: 'Kod kutusunu sepete ekle', requirement: 5, needs: ['2'], wave: 2, state: 'running', last_step: 'shop/cart.py düzenleniyor', files: [], tests: [], checkpoint: null, added: 0, removed: 0 },
            { n: '5', text: 'Kullanılan kodları raporla', requirement: 6, needs: ['3', '4'], wave: 3, state: 'open', files: [], tests: [], checkpoint: null, added: 0, removed: 0 },
          ],
          edited: { '1': ['1'] },
          paths: { 'requirements.md': 'specs/indirim-kodlari/requirements.md', 'design.md': 'specs/indirim-kodlari/design.md', 'tasks.md': 'specs/indirim-kodlari/tasks.md' },
          missing: [],
          error: '',
        },
      ],
      queue: [{ id: 'q1' }, { id: 'q2' }],
      comments: [
        { id: 'spec-c1', path: 'specs/indirim-kodlari/requirements.md', side: 'new', line: 3, text: '**User Story:** Kodlar ve süreleri tek bir yerde tanımlanır.', before: '', after: '', body: 'Süre neye göre bitiyor: tarihe mi, kullanım sayısına mı?', state: 'draft', conversation: '', spec: 'indirim-kodlari' },
      ],
      cost_today: 0.42,
      conversations: [
        { id: 'indirim-kodu', title: 'İndirim kodu ekle', state: 'waiting', updated: '2026-12-26T10:00:00' },
        { id: 'sepet-testleri', title: 'Sepet testleri', state: 'running', updated: '2026-12-26T09:50:00' },
        { id: 'kargo', title: 'Kargo ücreti hatası', state: 'done', updated: '2026-12-25T18:00:00' },
      ],
    },
    [copyA]: {
      copy_of: shop,
      changes: {
        files: [
          {
            path: 'shop/fees.py',
            added: 3,
            removed: 0,
            lines: lines([
              ['+', null, 1, 'FEE = 2'],
              ['+', null, 2, ''],
              ['+', null, 3, 'def fee(total):'],
            ]),
          },
        ],
        added: 3,
        removed: 0,
      },
      specs: [],
      queue: [],
      cost_today: 0,
      conversations: [{ id: 'kargo-kopya', title: 'Kargo ücreti', state: 'done', updated: '2026-12-26T09:00:00' }],
    },
    [copyB]: {
      copy_of: shop,
      changes: {
        files: [
          {
            path: 'shop/cart.py',
            added: 1,
            removed: 1,
            lines: lines([
              ['-', 15, null, '    return amount'],
              ['+', null, 15, '    return amount * 0.9'],
            ]),
          },
        ],
        added: 1,
        removed: 1,
      },
      specs: [],
      queue: [],
      cost_today: 0,
      conversations: [{ id: 'indirim-kopya', title: 'İndirim oranı', state: 'waiting', updated: '2026-12-26T10:05:00' }],
    },
    [blog]: {
      changes: { files: [], added: 0, removed: 0 },
      specs: [],
      queue: [],
      cost_today: 0,
      conversations: [{ id: 'rss', title: 'RSS akışı', state: 'done', updated: '2026-12-25T12:00:00' }],
    },
  }

  const pending = []
  let waiting = null
  let fakeModels = []
  const send = (...events) => {
    pending.push(...events)
    if (waiting) {
      const done = waiting
      waiting = null
      done({ ok: true, events: pending.splice(0) })
    }
  }
  const later = (ms, fn) => setTimeout(fn, ms)
  const conversationId = 'indirim-kodu'

  const script = () => {
    const steps = [
      [60, { type: 'plan', conversation: conversationId, items: [
        { text: 'Sepeti oku', state: 'done' },
        { text: 'Kodu uygula', state: 'done' },
        { text: 'Testlerini yaz', state: 'done' },
        { text: 'Kütüphaneyi kur', state: 'running' },
        { text: 'Arayüze ekle', state: 'open' },
      ] }],
      [120, { type: 'said', conversation: conversationId, text: 'Toplam tek bir yerde hesaplanıyor. Kodu oraya ekliyorum; bilinmeyen kod sessizce geçmeyecek, hata verecek.' }],
      [180, { type: 'step', conversation: conversationId, id: 's1', kind: 'read', state: 'done', title: 'shop/cart.py, shop/codes.py', output: 'shop/cart.py\nshop/codes.py' }],
      [240, { type: 'step', conversation: conversationId, id: 's2', kind: 'edit', state: 'done', title: 'shop/cart.py', diff: { added: 6, removed: 1 } }],
      [300, { type: 'step', conversation: conversationId, id: 's3', kind: 'edit', state: 'done', title: 'tests/test_codes.py', diff: { added: 7, removed: 0 } }],
      [360, { type: 'step', conversation: conversationId, id: 's4', kind: 'execute', state: 'done', title: 'pytest tests/test_codes.py', output: '2 passed' }],
      [420, { type: 'step', conversation: conversationId, id: 's5', kind: 'execute', state: 'running', title: 'pip install python-dateutil' }],
      [480, { type: 'approval', conversation: conversationId, request: 'r1', title: 'Bu komut internete çıkmak istiyor', detail: 'Tarihleri okumak için küçük bir kütüphane kuracak. Korumalı alanın dışında çalışır.', command: 'pip install python-dateutil', options: [
        { id: 'once', label: 'Bir kez izin ver', kind: 'allow_once' },
        { id: 'no', label: 'Reddet', kind: 'reject_once' },
      ] }],
    ]
    for (const [ms, event] of steps) later(ms, () => send(event))
  }

  const afterApproval = (option) => {
    send({ type: 'approval_gone', conversation: conversationId, request: 'r1' })
    if (option === 'once') {
      send(
        { type: 'step', conversation: conversationId, id: 's5', kind: 'execute', state: 'done', title: 'pip install python-dateutil' },
        { type: 'plan', conversation: conversationId, items: [
          { text: 'Sepeti oku', state: 'done' },
          { text: 'Kodu uygula', state: 'done' },
          { text: 'Testlerini yaz', state: 'done' },
          { text: 'Kütüphaneyi kur', state: 'done' },
          { text: 'Arayüze ekle', state: 'running' },
        ] },
        { type: 'said', conversation: conversationId, text: 'Kütüphane kuruldu. **Tarihler** artık okunuyor.' },
        { type: 'changed', root: shop },
        { type: 'finished', conversation: conversationId, reason: 'done' },
      )
    } else {
      send(
        { type: 'step', conversation: conversationId, id: 's5', kind: 'execute', state: 'failed', title: 'pip install python-dateutil' },
        { type: 'failed', conversation: conversationId, error: 'kurulum izni verilmedi' },
      )
    }
  }

  const api = {
    call: async (name, args = {}) => {
      if (name === 'start') {
        return {
          ok: true,
          texts,
          language: 'tr',
          appearance: (location.hash.match(/appearance=(\w+)/) || [])[1] || 'system',
          version: '0.28.0',
          projects: [
            { root: shop, name: 'shop' },
            { root: copyA, name: 'calm-otter-1a2b', copy_of: shop },
            { root: copyB, name: 'quiet-maple-9c', copy_of: shop },
            { root: blog, name: 'blog' },
          ],
        }
      }
      if (name === 'project') {
        const found = data[args.root]
        return found ? { ok: true, ...JSON.parse(JSON.stringify(found)) } : { ok: false, error: 'Bu klasör artık yok.' }
      }
      if (name === 'events') {
        return new Promise((resolve) => {
          if (pending.length) resolve({ ok: true, events: pending.splice(0) })
          else {
            waiting = resolve
            later(1000, () => {
              if (waiting === resolve) {
                waiting = null
                resolve({ ok: true, events: [] })
              }
            })
          }
        })
      }
      if (name === 'new_conversation') {
        const root = args.copy === 'own' ? copyA : args.root
        return { ok: true, root, name: root.split('/').pop(), copy_of: args.copy === 'own' ? shop : undefined, conversation: { id: 'yeni-is', title: 'Untitled', state: 'idle' } }
      }
      if (name === 'together' || name === 'bring_in') {
        const sides = [
          { name: 'calm-otter-1a2b', state: 'in', files: ['shop/fees.py'], conflicts: [], reason: '' },
          { name: 'quiet-maple-9c', state: 'conflict', files: ['shop/cart.py'], conflicts: ['shop/cart.py'], reason: '' },
        ]
        const brought = name === 'bring_in' ? ['shop/fees.py'] : []
        return {
          ok: true,
          included: ['calm-otter-1a2b'],
          lines: [],
          result: {
            copies: sides,
            included: ['calm-otter-1a2b'],
            overlaps: [],
            overlap_words: [],
            tests: { status: 'passed', reason: '' },
            culprits: [],
            unchecked: 0,
            brought,
          },
          files: brought,
        }
      }
      if (name === 'remove_copies') return { ok: true, removed: args.names }
      if (name === 'fit') return { ok: true, conversation: 'indirim-kopya' }
      if (name === 'send') {
        if (args.conversation === conversationId) {
          script()
          return { ok: true }
        }
        return { ok: true }
      }
      if (name === 'answer') {
        later(60, () => afterApproval(args.option))
        return { ok: true }
      }
      if (name === 'set_appearance') return { ok: true, appearance: args.appearance }
      if (name === 'project_map') {
        return { ok: true, hidden: 0, commit: 'preview', entries: [
          { name: 'anka', top: false, files: 40, items: 120 },
          { name: 'tests', top: false, files: 25, items: 30 },
          { name: 'Top level', top: true, files: 3, items: 9 },
        ] }
      }
      if (name === 'note_graph') {
        return { ok: true, total: 4, hidden: 0, nodes: [
          { id: 0, label: 'Use tabs in Python files', x: 50, y: 8 },
          { id: 1, label: 'Python files use tabs', x: 92, y: 50 },
          { id: 2, label: 'Tests run with pytest', x: 50, y: 92 },
          { id: 3, label: 'The client is in Turkish', x: 8, y: 50 },
        ], links: [{ a: 0, b: 1, why: 'shared' }, { a: 1, b: 2, why: 'named' }] }
      }
      if (name === 'models') {
        if (!location.hash.includes('nomodel') || fakeModels.length) {
          return { ok: true, models: fakeModels, current: '', default: 'gemini-flash', vision: true }
        }
        const providers = [['openrouter', 'OpenRouter', ''], ['anthropic', 'Anthropic', ''], ['openai', 'OpenAI', ''],
          ['gemini', 'Google Gemini', 'Use it for free work? Google uses free requests to improve its products. Only if billing is off in this project.'],
          ['deepseek', 'DeepSeek', ''], ['groq', 'Groq', 'Use it for free work? Only with the free plan: a paid plan’s key costs money.'], ['zai', 'zai', '']]
        return {
          ok: true, models: [], current: '', default: '', vision: false,
          no_model: ['No model is ready.', 'Choose a way below.'],
          setup: { providers: providers.map(([id, name, free]) => ({ id, name, free })) },
        }
      }
      if (name === 'model_setup_key') {
        fakeModels = [{ id: `${args.provider}/fast`, group: 'paid' }]
        return { ok: true, saved: args.provider, models: fakeModels }
      }
      if (name === 'model_setup_openrouter') {
        await new Promise((done) => setTimeout(done, location.hash.includes('waitbrowser') ? 60000 : 600))
        fakeModels = [{ id: 'openrouter/free', group: 'free' }]
        return { ok: true, saved: 'OpenRouter', models: fakeModels }
      }
      if (name === 'stop' || name === 'set_mode' || name === 'open_link') return { ok: true }
      if (name === 'sessions_board') return { ok: true, board: window.__ANKA_BOARD__ || {
        open: [{ session: 'indirim-kodu', label: 'Eski sepet işi', project: 'shop', busy: true, doing: 'giriş testleri' }],
        cards: [{ from: 'session-testler', label: 'Giriş testleri', kind: 'answer', text: 'Hata şifre alanında; üç testi geçmiyor.' }],
        work: [{ id: 'work-1', from: 'Belgeler', text: 'README.md dosyasını güncelle' }],
        started: [{ id: 'task-1', title: 'Belge', status: 'running' }, { id: 'task-2', title: 'Eski', status: 'succeeded' }],
      } }
      if (name === 'session_work') return { ok: true, text: args.yes ? 'README.md dosyasını güncelle' : '' }
      if (name === 'session_stop') return { ok: true, state: 'stopping' }
      if (name === 'session_commit_check') return { ok: true, proposal: { task: args.task, files: ['shop/cart.py'], message: 'Eski', digest: 'x', mixed: [] } }
      if (name === 'session_commit') return { ok: true, hash: '3f9c2a1' }
      if (name === 'session_uncommit') return { ok: true }
      if (name === 'conversation_rewind') return { ok: true, files: args.files ? ['shop/cart.py'] : [] }
      if (name === 'undo') return { ok: true }
      if (name === 'point_look' || name === 'point_mark' || name === 'point_again' || name === 'point_clear') {
        const shot = (moved) => 'data:image/svg+xml;base64,' + btoa(
          `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="600"><rect width="800" height="600" fill="#f5f0ea"/>` +
          `<rect x="60" y="60" width="680" height="120" fill="#e2dcd7"/><rect x="${40 + moved}" y="200" width="200" height="30" fill="#cfc6bd"/>` +
          `<rect x="40" y="120" width="120" height="40" rx="8" fill="#ffd166"/><text x="60" y="146" font-size="18">Kaydet</text></svg>`)
        const element = { tag: 'button', id: 'save', classes: ['btn', 'primary'], text: 'Kaydet', box: { x: 40, y: 120, width: 120, height: 40 }, selector: '#save', matches: 1, path: 'html > body > button' }
        if (name === 'point_look') return { ok: true, page: { url: 'index.html', picture: shot(0), problems: ['console error: late'], loaded: true } }
        if (name === 'point_mark') return { ok: true, point: { url: 'index.html', element, sources: ['index.html:12: <button id="save" class="btn primary">Kaydet</button>'], problems: [], picture: shot(0), attach: true } }
        if (name === 'point_again') return { ok: true, before: shot(0), after: shot(60), element: { ...element, box: { ...element.box, width: 160 } }, moved: ['html > body > div:nth-of-type(2): moved +0 px across, +12 px down'], new_problems: [], lines: ['Other elements moved or changed size:', '- html > body > div:nth-of-type(2): moved +0 px across, +12 px down'] }
        return { ok: true }
      }
      if (name === 'run_task' || name === 'run_rest') return { ok: true }
      if (name === 'spec_update') return { ok: true, running: { spec: args.spec, task: 'changed' } }
      if (name === 'spec_add') return { ok: true, requirement: 7 }
      if (name === 'spec_send_comments') return { ok: true, sent: 1, conversation: 'indirim-kodu' }
      if (name === 'spec_plan') return { ok: true, conversation: 'plan-1', spec: args.name, file: args.file || 'requirements.md' }
      if (name === 'spec_edit') {
        const spec = data[shop].specs[0]
        const row = spec.map.requirements.find((item) => String(item.n) === args.n)
        if (!row || !args.text) return { ok: false, error: 'Bu cümle boş olamaz.' }
        row.text = args.text
        row.state = 'changed'
        spec.edited = { ...spec.edited, [args.n]: row.tasks }
        return { ok: true, affected: row.tasks }
      }
      if (name === 'open_project') return { ok: true, project: null }
      if (name === 'comment') {
        const found = data[args.root]
        const comment = { id: `c${Date.now()}`, path: args.path, side: args.side || 'new', line: args.line, text: args.text || 'def total(cart, code=None):', body: args.body, state: 'draft', conversation: '' }
        found.comments = [...(found.comments || []), comment]
        return { ok: true, comment }
      }
      if (name === 'drop_comment') {
        const found = data[args.root]
        found.comments = (found.comments || []).filter((item) => item.id !== args.id)
        return { ok: true }
      }
      if (name === 'send_comments') {
        const found = data[shop]
        const drafts = (found.comments || []).filter((item) => item.state === 'draft')
        found.comments = (found.comments || []).map((item) => ({ ...item, state: 'open', conversation: args.conversation }))
        return { ok: true, sent: drafts.length }
      }
      if (name === 'take_back') {
        const found = data[args.root]
        found.last_change = null
        return { ok: true, taken: [args.path] }
      }
      if (name === 'proof') {
        return {
          ok: true,
          proof: {
            command: 'python -m pytest -q',
            items: [
              { key: 'tests', state: 'ok', text: 'Tests passed after 2 tries: python -m pytest -q' },
              { key: 'old_code', state: 'warning', text: 'The changed tests also pass without the change' },
              { key: 'untested', state: 'warning', text: 'No test runs these new lines: shop/cart.py:17-19' },
              { key: 'changed_tests', state: 'ok', text: 'No test file was changed' },
              { key: 'security', state: 'ok', text: 'No known security problem in the new lines' },
              { key: 'site_check', state: 'warning', text: 'Site checked: 2 pages, 6 buttons, 1 problem', picture_url: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAABkCAIAAACO1KzYAAABFElEQVR4nO3RwQnDQBDAwKvJ73un/wJcRQh5p4qwPjGgAgSz9n4p3Bo/0F8DHA9wPMDxAMcDHA9wPMDxAMcDHA9wPMDxAMdb389b4QDHAxwPcDzA8QDHAxwPcDzA8QDHAxwPcDzA8QDHAxwPcDzA8QDHAxwPcDzA8QDHAxwPcDzA8QDHGwO+99VrnBMwYMCAAQMG/JQAAwYMGDBgwIDPb5wTMGDAgAEDBvyUAAMGDBgwYMCAz2+cEzBgwIB1UIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY4HOB7geIDjAY73A7BzEwQ8RN+LAAAAAElFTkSuQmCC' },
              { key: 'cost', state: 'info', text: 'Cost of the task: $0.0123' },
            ],
            choices: [
              { text: 'An expired code is refused with a message (other option: it is ignored) - shop/cart.py:17', request: 'other 1' },
              { text: 'Codes are compared without regard to upper and lower case (other option: exactly as typed)', request: 'other 2' },
            ],
          },
        }
      }
      if (name === 'earlier_conversations') return { ok: true, conversations: [], more: false }
      if (name === 'settings_view') return { ok: true, language: 'tr', languages: [['tr', 'Türkçe'], ['en', 'English']], appearance: 'system', notify: 'always', quiet_hours: '' }
      if (name === 'open_conversation') return { ok: true, conversation: { id: args.session, title: args.title, state: 'idle' } }
      return { ok: true } // Every other call the page makes is answered, so no error shows in the pictures.
    },
  }
  window.pywebview = { api }
  setTimeout(() => window.dispatchEvent(new Event('pywebviewready')), 0)

  // Harness only: '#demo' types and sends the design's first message; '#demo-spec' opens the spec.
  if (location.hash.includes('demo')) {
    later(400, () => {
      const input = document.getElementById('ask')
      if (!input) return
      input.value = 'Sepete indirim kodu ekle. Süresi geçmiş kodlar da söylensin.'
      document.getElementById('composer').requestSubmit()
    })
  }
  // Harness only: '#planned' ends the first answer as a finished plan that waits for the go.
  if (location.hash.includes('planned')) later(3400, () => send({ type: 'planned', conversation: conversationId }))
  // Harness only: '#rewind' opens the question beside the first request.
  if (location.hash.includes('rewind')) later(4200, () => { const button = document.querySelector('.rewind'); if (button) button.click() })
  if (location.hash.includes('allow')) {
    later(2400, () => {
      const button = [...document.querySelectorAll('#approvals button')].find((element) => element.textContent.includes('izin'))
      if (button) button.click()
    })
  }
  if (location.hash.includes('deny')) {
    later(2400, () => {
      const button = [...document.querySelectorAll('#approvals button')].find((element) => element.textContent.includes('Reddet'))
      if (button) button.click()
    })
  }
  if (location.hash.includes('together')) {
    later(1500, () => {
      const button = document.querySelector('.together .actions .btn')
      if (button) button.click()
    })
  }
  if (location.hash.includes('bring')) {
    later(2600, () => {
      const button = document.querySelector('.together .actions .btn.primary')
      if (button && !button.disabled) button.click()
    })
  }
  // Harness only: '#list' opens the list, '#more' the menu, '#changes' the changes sheet, '#gear' the settings menu, '#chatpop' this conversation's menu, '#boardline' the sessions line, '#new' a new job.
  if (location.hash.includes('setupkey')) later(1500, () => { const way = document.querySelectorAll('.setup-way')[1]; if (way) way.click() })
  if (location.hash.includes('setuplocal')) later(1500, () => { const way = document.querySelectorAll('.setup-way')[2]; if (way) way.click() })
  if (location.hash.includes('waitbrowser')) later(1500, () => { const way = document.querySelector('.setup-way.primary'); if (way) way.click() })
  if (location.hash.includes('list')) later(300, () => document.getElementById('title-button').click())
  if (location.hash.includes('more')) later(300, () => document.getElementById('more-button').click())
  if (location.hash.includes('changes')) later(300, () => document.getElementById('changes-pill').click())
  if (location.hash.includes('plus')) later(300, () => document.getElementById('plus-button').click())
  if (location.hash.includes('modepop')) later(300, () => document.getElementById('mode-button').click())
  if (location.hash.includes('chatpop')) later(300, () => document.getElementById('chat-button').click())
  if (location.hash.includes('gear')) later(300, () => document.getElementById('side-settings').click())
  if (location.hash.includes('boardline')) later(2500, () => { const line = document.querySelector('#board .board-line'); if (line) line.click() })
  if (location.hash.includes('newjob') || location.hash.includes('new-')) {
    later(300, () => document.getElementById('new-job').click())
  }
  if (location.hash.includes('tab-')) {
    later(1700, () => {
      const word = location.hash.includes('tab-req') ? 'Gereksinimler' : location.hash.includes('tab-task') ? 'Görevler' : ''
      const tab = [...document.querySelectorAll('.tab')].find((element) => element.textContent.includes(word))
      if (tab) tab.click()
    })
  }
  if (location.hash.includes('activity')) {
    later(1000, () => {
      const line = document.querySelector('.activity-line')
      if (line) line.click()
    })
  }
  if (location.hash.includes('action')) {
    later(1200, () => {
      const row = [...document.querySelectorAll('.action-head')].find((element) => element.textContent.includes('pytest'))
      if (row) row.click()
    })
  }
  if (location.hash.includes('worked')) {
    later(3600, () => {
      const line = document.querySelector('.worked-line')
      if (line) line.click()
      document.getElementById('body').scrollTop = 0
    })
  }
  if (location.hash.includes('spec')) {
    later(1500, () => {
      const item = [...document.querySelectorAll('.menu-item')].find((element) => element.textContent.includes('İndirim kodları'))
      if (item) item.click()
    })
  }
})()
