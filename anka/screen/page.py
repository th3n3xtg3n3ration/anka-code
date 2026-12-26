"""
The single static page served by `anka screen`.

Plain HTML, CSS and JavaScript with no CDN, no build step and no external
requests. Data is only ever written with textContent or createElement, never
with markup strings. The script and the style carry a per-response nonce, so
no inline code runs without it.
"""

NONCE_MARK = "__NONCE__"

SCREEN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Anka Screen</title>
<style nonce="__NONCE__">
:root {
  color-scheme: light dark;
  --bg: #f5f6f8; --panel: #ffffff; --text: #1b1f24; --muted: #5b6470;
  --border: #d9dde3; --accent: #0b6bcb; --ok: #1a7f37; --bad: #cf222e;
  --warn: #9a6700; --code: #f0f2f5; --hunk: #0969da; --bar: #e4e8ee;
  --wait-bg: #fff8e5; --wait-border: #d4a72c;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1216; --panel: #171b21; --text: #e6e9ee; --muted: #9aa4b1;
    --border: #2a313b; --accent: #6cb6ff; --ok: #56d364; --bad: #ff7b72;
    --warn: #e3b341; --code: #0b0e12; --hunk: #79c0ff; --bar: #2a313b;
    --wait-bg: #2b2412; --wait-border: #e3b341;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg); color: var(--text);
}
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
header {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px;
  padding: 10px 16px; border-bottom: 1px solid var(--border); background: var(--panel);
  position: sticky; top: 0; z-index: 1;
}
header h1 { font-size: 16px; margin: 0; }
.meta { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.skip {
  position: absolute; left: -9999px; top: 0; background: var(--panel); padding: 4px 8px;
}
.skip:focus { left: 8px; top: 8px; z-index: 2; }
main {
  display: grid; gap: 14px; padding: 14px 16px 24px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr));
}
section {
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 12px 14px; min-width: 0;
}
section.wide { grid-column: 1 / -1; }
section h2 {
  font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted);
  margin: 0 0 8px; display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
h3 { font-size: 14px; margin: 0 0 2px; overflow-wrap: anywhere; }
p { margin: 4px 0; }
.note { color: var(--muted); font-size: 12px; margin: 4px 0; overflow-wrap: anywhere; }
.empty { color: var(--muted); padding: 6px 0; }
.empty strong { color: var(--text); font-weight: 600; }
.error { color: var(--bad); }
ul { list-style: none; margin: 0; padding: 0; }
li { padding: 7px 0; border-top: 1px solid var(--border); overflow-wrap: anywhere; min-width: 0; }
li:first-child { border-top: none; }
.tag {
  display: inline-block; font-size: 11px; padding: 0 6px; border-radius: 4px;
  border: 1px solid var(--border); color: var(--muted); margin-right: 6px; white-space: nowrap;
}
.tag.added, .tag.untracked, .tag.done, .tag.succeeded { color: var(--ok); }
.tag.deleted, .tag.failed { color: var(--bad); }
.tag.modified, .tag.renamed, .tag.working, .tag.running, .tag.current { color: var(--warn); }
.path { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px; overflow-wrap: anywhere; }
.muted { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.waiting {
  border: 1px solid var(--wait-border); background: var(--wait-bg); border-radius: 6px;
  padding: 8px 10px; margin: 8px 0;
}
.waiting strong { display: block; }
progress {
  width: 100%; height: 8px; appearance: none; -webkit-appearance: none; border: 0;
  background: var(--bar); border-radius: 4px; overflow: hidden; margin: 6px 0 2px;
}
progress::-webkit-progress-bar { background: var(--bar); }
progress::-webkit-progress-value { background: var(--ok); }
progress::-moz-progress-bar { background: var(--ok); }
.checklist li { display: flex; gap: 8px; align-items: flex-start; }
.checklist input { margin-top: 4px; flex: none; }
.columns { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); }
.column { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 8px; min-width: 0; }
.column h3 { font-size: 12px; text-transform: uppercase; color: var(--muted); display: flex; justify-content: space-between; }
.card { background: var(--panel); border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; margin-top: 6px; }
details summary { cursor: pointer; padding: 2px 0; }
details[open] > summary { margin-bottom: 4px; }
pre {
  background: var(--code); border: 1px solid var(--border); border-radius: 6px;
  padding: 8px; overflow: auto; max-height: 420px; font: 12px/1.45 ui-monospace, Menlo, monospace;
  margin: 6px 0 0; white-space: pre; tab-size: 4;
}
.diff-add { color: var(--ok); display: block; }
.diff-del { color: var(--bad); display: block; }
.diff-hunk { color: var(--hunk); display: block; }
.counts { font-family: ui-monospace, Menlo, monospace; font-size: 12px; white-space: nowrap; }
.add { color: var(--ok); } .del { color: var(--bad); }
</style>
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<header>
  <div>
    <h1>Anka Screen</h1>
    <div class="meta" id="meta" role="status" aria-live="polite">Loading...</div>
  </div>
  <div class="meta" id="updated"></div>
</header>
<main id="content">
  <section class="wide" id="live-panel" aria-labelledby="live-title">
    <h2 id="live-title"></h2><div id="live"></div>
  </section>
  <section class="wide" id="queue-panel" aria-labelledby="queue-title">
    <h2 id="queue-title"></h2><div id="queue"></div>
  </section>
  <section id="specs-panel" aria-labelledby="specs-title">
    <h2 id="specs-title"></h2><div id="specs"></div>
  </section>
  <section class="wide" id="changes-panel" aria-labelledby="changes-title">
    <h2 id="changes-title"></h2><div id="changes"></div>
  </section>
  <section class="wide" id="sessions-panel" aria-labelledby="sessions-title">
    <h2 id="sessions-title"></h2><div id="sessions"></div>
  </section>
</main>
<script nonce="__NONCE__">
(function () {
  "use strict";
  // The access token is the first path segment: /<token>/
  var token = window.location.pathname.split("/").filter(Boolean)[0] || "";
  var base = "/" + encodeURIComponent(token) + "/";
  var lang = "en";
  var busy = false;
  var last = {};

  var STRINGS = {
    en: {
      live: "Running now", queue: "Task queue", specs: "Specs", changes: "Changes",
      sessions: "Sessions", updated: "Updated", loading: "Loading...",
      idle: "Nothing is running in this project.",
      idleNext: "Start a task in a terminal with anka, or run anka run \\"your task\\" here.",
      waiting: "Waiting for you in the terminal", approval: "Approval needed for",
      question: "A question for you", now: "Now", thinking: "Thinking...",
      mode: "Mode", model: "Model", cost: "Cost", started: "Started", plan: "Plan",
      stepsDone: "steps done", changed: "Changed files", subagents: "Sub-agents",
      none: "None yet", col_waiting: "Waiting", col_working: "Working",
      col_done: "Done", col_failed: "Failed", colEmpty: "Nothing here",
      queueNone: "No tasks yet. Queue one with anka run \\"your task\\" and it appears here.",
      queueBad: "The task queue cannot be read right now.",
      specsNone: "No specs yet. Create one in the console with /spec new <name>.",
      missing: "Missing files", progressNone: "No task list yet", noTasks: "No checkboxes",
      changesNone: "No uncommitted changes. Edits show here until they are committed.",
      changesNoRepo: "This folder is not a git repository, so changes cannot be listed.",
      changesCount: "files changed", diffOmitted: "No diff shown",
      showingFirst: "Showing the first files only.", cut: "The diff was shortened.",
      lastTask: "Last task", kept: "kept",
      sessionsNone: "No saved conversations in this project yet.",
      total: "Total", turns: "turns", recent: "Recent requests", untitled: "Untitled",
      error: "Request failed", expired: "This link is no longer valid. Restart anka screen.",
      done: "done", current: "in progress", pending: "to do", optional: "optional",
      statuses: { queued: "queued", running: "running", succeeded: "succeeded",
        cancelled: "cancelled", failed: "failed" },
      repeated: "repeated", attempts: "attempts", budget: "budget"
    },
    tr: {
      live: "Şu an çalışanlar", queue: "Görev kuyruğu", specs: "Spesifikasyonlar",
      changes: "Değişiklikler", sessions: "Oturumlar", updated: "Güncellendi",
      loading: "Yükleniyor...",
      idle: "Bu projede şu an bir şey çalışmıyor.",
      idleNext: "Terminalde anka ile bir görev başlatın ya da anka run \\"göreviniz\\" yazın.",
      waiting: "Terminalde sizi bekliyor", approval: "Onay gerekiyor:",
      question: "Size bir soru var", now: "Şimdi", thinking: "Düşünüyor...",
      mode: "Mod", model: "Model", cost: "Maliyet", started: "Başladı", plan: "Plan",
      stepsDone: "adım tamamlandı", changed: "Değişen dosyalar", subagents: "Alt ajanlar",
      none: "Henüz yok", col_waiting: "Bekliyor", col_working: "Çalışıyor",
      col_done: "Tamam", col_failed: "Başarısız", colEmpty: "Burada boş",
      queueNone: "Henüz görev yok. anka run \\"göreviniz\\" ile bir görev ekleyin; burada görünür.",
      queueBad: "Görev kuyruğu şu an okunamıyor.",
      specsNone: "Henüz spesifikasyon yok. Konsolda /spec new <ad> ile bir tane oluşturun.",
      missing: "Eksik dosyalar", progressNone: "Görev listesi yok", noTasks: "Onay kutusu yok",
      changesNone: "Commit edilmemiş değişiklik yok. Değişiklikler commit edilene kadar burada görünür.",
      changesNoRepo: "Bu klasör bir git deposu değil, bu yüzden değişiklikler listelenemiyor.",
      changesCount: "dosya değişti", diffOmitted: "Fark gösterilmiyor",
      showingFirst: "Yalnızca ilk dosyalar gösteriliyor.", cut: "Fark kısaltıldı.",
      lastTask: "Son görev", kept: "saklanan",
      sessionsNone: "Bu projede kayıtlı bir konuşma henüz yok.",
      total: "Toplam", turns: "tur", recent: "Son istekler", untitled: "Adsız",
      error: "İstek başarısız", expired: "Bu bağlantı artık geçerli değil. anka screen'i yeniden başlatın.",
      done: "tamam", current: "sürüyor", pending: "yapılacak", optional: "isteğe bağlı",
      statuses: { queued: "sırada", running: "çalışıyor", succeeded: "başarılı",
        cancelled: "iptal", failed: "başarısız" },
      repeated: "tekrarlanan", attempts: "deneme", budget: "bütçe"
    }
  };

  function tr(key) {
    var table = STRINGS[lang] || STRINGS.en;
    return table[key] !== undefined ? table[key] : STRINGS.en[key];
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }

  function empty(text, next) {
    var node = el("div", "empty", text);
    if (next) { node.appendChild(el("p", "muted", next)); }
    return node;
  }

  function when(stamp) {
    if (!stamp) { return ""; }
    var date = new Date(stamp);
    if (isNaN(date.getTime())) { return ""; }
    return date.toLocaleString(lang === "tr" ? "tr-TR" : "en-US");
  }

  function money(value) { return "$" + Number(value || 0).toFixed(4); }

  function progress(done, total, label) {
    var bar = document.createElement("progress");
    bar.max = Math.max(total, 1);
    bar.value = Math.min(done, Math.max(total, 1));
    bar.setAttribute("aria-label", label);
    return bar;
  }

  function statusWord(status) {
    var names = tr("statuses");
    return names[status] || status;
  }

  function planState(status) {
    var text = String(status || "").toLowerCase();
    if (/done|complete|finish|succeed/.test(text)) { return "done"; }
    if (/progress|running|doing|current|active/.test(text)) { return "current"; }
    return "pending";
  }

  function planLabel(state) { return tr(state === "done" ? "done" : state === "current" ? "current" : "pending"); }

  // Keeps what the reader opened, scrolled to or focused across a redraw.
  function capture(host) {
    var state = { open: {}, scroll: {}, focus: null };
    host.querySelectorAll("details[data-key]").forEach(function (d) { state.open[d.dataset.key] = d.open; });
    host.querySelectorAll("[data-scroll-key]").forEach(function (n) { state.scroll[n.dataset.scrollKey] = n.scrollTop; });
    var active = document.activeElement;
    if (active && host.contains(active) && active.dataset && active.dataset.key) { state.focus = active.dataset.key; }
    return state;
  }

  function restore(host, state) {
    host.querySelectorAll("details[data-key]").forEach(function (d) {
      if (state.open[d.dataset.key]) { d.open = true; }
    });
    host.querySelectorAll("[data-scroll-key]").forEach(function (n) {
      if (state.scroll[n.dataset.scrollKey]) { n.scrollTop = state.scroll[n.dataset.scrollKey]; }
    });
    if (state.focus) {
      host.querySelectorAll("[data-key]").forEach(function (node) {
        if (node.dataset.key === state.focus && document.activeElement !== node) {
          node.focus({ preventScroll: true });
        }
      });
    }
  }

  // Redraws a panel only when its data changed, keeping the reader's place.
  function paint(id, data, build) {
    var signature = JSON.stringify([lang, data]);
    if (last[id] === signature) { return; }
    last[id] = signature;
    var host = document.getElementById(id);
    var state = capture(host);
    while (host.firstChild) { host.removeChild(host.firstChild); }
    build(data).forEach(function (node) { host.appendChild(node); });
    restore(host, state);
  }

  function fetchJson(name) {
    return fetch(base + "api/" + name, { cache: "no-store", credentials: "omit" })
      .then(function (res) {
        if (res.status === 401) { throw new Error(tr("expired")); }
        if (!res.ok) { throw new Error(tr("error") + ": " + res.status); }
        return res.json();
      });
  }

  function buildLive(data) {
    var nodes = [];
    if (!data.runs.length) {
      nodes.push(empty(tr("idle"), tr("idleNext")));
      return nodes;
    }
    data.runs.forEach(function (run, index) {
      var card = el("div", "card");
      card.appendChild(el("h3", "", run.title || tr("untitled")));
      card.appendChild(el("div", "muted", tr("mode") + ": " + (run.mode || "-") + " · " +
        tr("model") + ": " + (run.model || "-") + " · " + tr("cost") + ": " + money(run.cost_usd) +
        " · " + tr("started") + " " + when(run.started_at)));
      if (run.waiting) {
        var box = el("div", "waiting");
        box.setAttribute("role", "status");
        box.appendChild(el("strong", "", tr("waiting")));
        var about = run.waiting.kind === "question" ? tr("question") :
          tr("approval") + " " + (run.waiting.about || "");
        box.appendChild(el("div", "", about));
        if (run.waiting.text) { box.appendChild(el("div", "muted", run.waiting.text)); }
        card.appendChild(box);
      }
      var now = run.current_tool ? run.current_tool + (run.current_target ? " " + run.current_target : "") :
        (run.current_label || tr("thinking"));
      card.appendChild(el("p", "", tr("now") + ": " + now));
      if (run.plan.length) {
        var done = run.plan.filter(function (s) { return planState(s.status) === "done"; }).length;
        card.appendChild(el("div", "muted", tr("plan") + " · " + done + "/" + run.plan.length + " " + tr("stepsDone")));
        card.appendChild(progress(done, run.plan.length, tr("plan")));
        var list = el("ul", "checklist");
        run.plan.forEach(function (step) {
          var state = planState(step.status);
          var item = el("li");
          var box = el("input");
          box.type = "checkbox";
          box.checked = state === "done";
          box.disabled = true;
          box.setAttribute("aria-label", planLabel(state) + ": " + step.step);
          item.appendChild(box);
          var text = el("div", "", step.step);
          text.appendChild(el("span", "tag " + state, planLabel(state)));
          item.appendChild(text);
          list.appendChild(item);
        });
        card.appendChild(list);
      }
      if (run.subagents.length) {
        card.appendChild(el("div", "muted", tr("subagents")));
        run.subagents.forEach(function (agent) {
          card.appendChild(el("div", "note", agent.name + " · " + agent.status));
        });
      }
      if (run.changed_files.length) {
        card.appendChild(el("div", "muted", tr("changed")));
        run.changed_files.forEach(function (path) { card.appendChild(el("div", "path", path)); });
      }
      nodes.push(card);
    });
    return nodes;
  }

  function buildQueue(data) {
    var nodes = [];
    if (!data.available && data.note) { nodes.push(el("p", "error", tr("queueBad") + " " + data.note)); }
    var total = 0;
    ["waiting", "working", "done", "failed"].forEach(function (key) { total += data.columns[key].length; });
    if (!total) { nodes.push(empty(tr("queueNone"))); }
    var grid = el("div", "columns");
    ["waiting", "working", "done", "failed"].forEach(function (key) {
      var column = el("div", "column");
      var head = el("h3", "");
      head.appendChild(document.createTextNode(tr("col_" + key)));
      head.appendChild(el("span", "muted", data.columns[key].length));
      column.appendChild(head);
      if (!data.columns[key].length) { column.appendChild(el("div", "muted", tr("colEmpty"))); }
      data.columns[key].forEach(function (task) {
        var card = el("div", "card");
        card.appendChild(el("div", "", task.description));
        var meta = [statusWord(task.status), when(task.finished_at || task.created_at)];
        if (task.attempts) { meta.push(tr("attempts") + " " + task.attempts); }
        if (task.budget_usd) { meta.push(tr("budget") + " " + money(task.budget_usd)); }
        if (task.repeated) { meta.push(tr("repeated")); }
        card.appendChild(el("div", "muted", meta.filter(Boolean).join(" · ")));
        if (task.error) { card.appendChild(el("div", "error", task.error)); }
        column.appendChild(card);
      });
      grid.appendChild(column);
    });
    nodes.push(grid);
    return nodes;
  }

  function buildSpecs(data) {
    var nodes = [];
    if (!data.specs.length) { nodes.push(empty(tr("specsNone"))); return nodes; }
    data.specs.forEach(function (spec) {
      var card = el("div", "card");
      card.appendChild(el("h3", "", spec.name));
      card.appendChild(el("div", "muted", spec.relative));
      if (spec.error) {
        card.appendChild(el("div", "error", spec.error));
      } else if (spec.total) {
        card.appendChild(el("div", "muted", spec.done + "/" + spec.total));
        card.appendChild(progress(spec.done, spec.total, spec.name));
      } else {
        card.appendChild(el("div", "muted", tr("progressNone")));
      }
      if (spec.missing.length) { card.appendChild(el("div", "note", tr("missing") + ": " + spec.missing.join(", "))); }
      if (spec.tasks.length) {
        var list = el("ul", "checklist");
        spec.tasks.forEach(function (task) {
          var item = el("li");
          var box = el("input");
          box.type = "checkbox";
          box.checked = task.done;
          box.disabled = true;
          box.setAttribute("aria-label", task.number + " " + task.title);
          item.appendChild(box);
          item.appendChild(el("div", "", task.number + " " + task.title +
            (task.optional ? " (" + tr("optional") + ")" : "")));
          list.appendChild(item);
        });
        card.appendChild(list);
      } else {
        card.appendChild(el("div", "muted", tr("noTasks")));
      }
      spec.documents.forEach(function (doc) {
        var details = el("details");
        details.dataset.key = "doc:" + spec.name + "/" + doc.file;
        details.appendChild(el("summary", "muted", doc.file + (doc.truncated ? " · " + tr("cut") : "")));
        var pre = el("pre");
        pre.dataset.scrollKey = details.dataset.key;
        pre.textContent = doc.content;
        details.appendChild(pre);
        card.appendChild(details);
      });
      nodes.push(card);
    });
    return nodes;
  }

  function buildChanges(data) {
    var nodes = [];
    if (!data.is_git_repository) { nodes.push(empty(tr("changesNoRepo"))); return nodes; }
    if (!data.files.length) { nodes.push(empty(tr("changesNone"))); return nodes; }
    var added = 0, removed = 0;
    data.files.forEach(function (file) { added += file.additions; removed += file.deletions; });
    var summary = el("p", "muted", data.total_files + " " + tr("changesCount") + " · ");
    summary.appendChild(el("span", "add", "+" + added));
    summary.appendChild(document.createTextNode(" "));
    summary.appendChild(el("span", "del", "-" + removed));
    nodes.push(summary);
    if (data.truncated) { nodes.push(el("p", "note", tr("showingFirst"))); }
    var list = el("ul");
    data.files.forEach(function (file) {
      var item = el("li");
      var details = el("details");
      details.dataset.key = "chg:" + file.path;
      var head = el("summary");
      head.appendChild(el("span", "tag " + file.status, file.status));
      head.appendChild(el("span", "path", file.path));
      head.appendChild(el("span", "counts", "  +" + file.additions + " -" + file.deletions));
      details.appendChild(head);
      if (file.renamed_from) { details.appendChild(el("div", "muted", file.renamed_from)); }
      if (file.diff) {
        var pre = el("pre");
        pre.dataset.scrollKey = details.dataset.key;
        file.diff.split("\\n").forEach(function (line) {
          var cls = "";
          if (line.indexOf("+") === 0 && line.indexOf("+++") !== 0) { cls = "diff-add"; }
          else if (line.indexOf("-") === 0 && line.indexOf("---") !== 0) { cls = "diff-del"; }
          else if (line.indexOf("@@") === 0) { cls = "diff-hunk"; }
          pre.appendChild(el("span", cls, line));
        });
        if (file.diff_truncated) { details.appendChild(el("div", "muted", tr("cut"))); }
        details.appendChild(pre);
      } else if (file.diff_omitted) {
        details.appendChild(el("div", "muted", file.diff_omitted));
      }
      item.appendChild(details);
      list.appendChild(item);
    });
    nodes.push(list);
    return nodes;
  }

  function buildSessions(data) {
    var nodes = [];
    if (!data.sessions.length) { nodes.push(empty(tr("sessionsNone"))); return nodes; }
    nodes.push(el("p", "muted", tr("total") + ": " + money(data.total_cost_usd)));
    var list = el("ul");
    data.sessions.forEach(function (session) {
      var item = el("li");
      item.appendChild(el("h3", "", session.title || tr("untitled")));
      item.appendChild(el("div", "muted", session.session_id + " · " + (session.model_name || "-") +
        " · " + session.turn_count + " " + tr("turns") + " · " + money(session.total_cost_usd) +
        " · " + when(session.updated_at)));
      if (session.recent_turns.length) {
        var details = el("details");
        details.dataset.key = "ses:" + session.session_id;
        details.appendChild(el("summary", "muted", tr("recent")));
        session.recent_turns.forEach(function (turn) {
          details.appendChild(el("div", "note", "- " + turn.prompt));
        });
        item.appendChild(details);
      }
      list.appendChild(item);
    });
    nodes.push(list);
    return nodes;
  }

  function setMeta(overview) {
    var text = overview.workspace_name + " · anka " + overview.anka_version + " · " +
      (overview.is_git_repository ? "git" : "no git");
    if (overview.last_task && overview.last_task.requests.length) {
      text += " · " + tr("lastTask") + ": " + overview.last_task.requests[overview.last_task.requests.length - 1];
    }
    document.getElementById("meta").textContent = text;
  }

  function setHeadings() {
    document.getElementById("live-title").textContent = tr("live");
    document.getElementById("queue-title").textContent = tr("queue");
    document.getElementById("specs-title").textContent = tr("specs");
    document.getElementById("changes-title").textContent = tr("changes");
    document.getElementById("sessions-title").textContent = tr("sessions");
    document.documentElement.lang = lang;
    document.title = "Anka Screen";
  }

  function load() {
    if (busy || document.hidden) { return; }
    busy = true;
    var names = ["overview", "live", "queue", "changes", "specs", "sessions"];
    Promise.all(names.map(fetchJson)).then(function (r) {
      lang = r[0].language === "tr" ? "tr" : "en";
      setHeadings();
      setMeta(r[0]);
      paint("live", r[1], buildLive);
      paint("queue", r[2], buildQueue);
      paint("changes", r[3], buildChanges);
      paint("specs", r[4], buildSpecs);
      paint("sessions", r[5], buildSessions);
      document.getElementById("updated").textContent = tr("updated") + " " +
        new Date().toLocaleTimeString(lang === "tr" ? "tr-TR" : "en-US");
    }).catch(function (err) {
      var meta = document.getElementById("meta");
      meta.textContent = "";
      meta.appendChild(el("span", "error", err.message));
    }).then(function () { busy = false; });
  }

  setHeadings();
  load();
  setInterval(load, 2000);
})();
</script>
</body>
</html>
"""
