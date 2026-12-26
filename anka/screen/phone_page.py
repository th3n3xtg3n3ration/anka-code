# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
The page of `anka phone`: for a small screen, read only, with two actions (stop and pair).

Plain HTML, CSS and JavaScript with no outside resource. Every text comes from the server
(anka/screen/phone_texts.py, translated by the console) and is written with textContent only,
never as markup. The script and the style carry a per-response nonce.
"""

NONCE_MARK = "__NONCE__"
TOKEN_MARK = "__TOKEN__"

PHONE_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="anka-token" content="__TOKEN__">
<title>Anka phone</title>
<style nonce="__NONCE__">
:root {
  color-scheme: light dark;
  --bg: #fbf8f5; --card: #ffffff; --ink: #1b1518; --sub: #665c56; --line: #e2dcd7;
  --hero: #ffd070; --good: #1c7038; --bad: #b3261e; --warn: #8a5300; --btn: #1b1518; --btnink: #ffffff;
  --danger: #b3261e; --dangerink: #ffffff;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #16120f; --card: #221c18; --ink: #f5ede6; --sub: #b3a59a; --line: #382f28;
    --hero: #34180f; --good: #7fd88f; --bad: #ff8d85; --warn: #ffc857; --btn: #ffc857; --btnink: #1b1518;
    --danger: #ff8d85; --dangerink: #1b1518;
  }
}
[hidden] { display: none !important; }
* { box-sizing: border-box; }
html, body { margin: 0; }
body {
  background: var(--bg); color: var(--ink); overflow-wrap: anywhere;
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
:focus-visible { outline: 3px solid var(--warn); outline-offset: 2px; border-radius: 4px; }
header { background: var(--hero); color: var(--ink); padding: 16px 16px 14px; }
header h1 { margin: 0; font-size: 22px; line-height: 1.2; }
header p { margin: 4px 0 0; }
.warn { color: var(--warn); font-size: 14px; }
main { padding: 12px 16px 40px; max-width: 640px; margin: 0 auto; }
section { margin-top: 18px; }
h2 { font-size: 18px; margin: 0 0 8px; }
h3 { font-size: 16px; margin: 0; }
.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 12px 14px; margin: 0 0 10px; display: flex; flex-direction: column; gap: 6px;
}
.muted { color: var(--sub); font-size: 14px; }
.tag { display: inline-block; font-size: 13px; border: 1px solid var(--line); border-radius: 999px; padding: 0 8px; }
.tag.failed { color: var(--bad); }
.tag.done { color: var(--good); }
.error { color: var(--bad); font-size: 14px; }
.waiting { color: var(--warn); font-weight: 600; }
ul { margin: 0; padding-left: 20px; }
button {
  font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--card); color: var(--ink); cursor: pointer;
}
button.primary { background: var(--btn); color: var(--btnink); border-color: var(--btn); }
button.danger { background: var(--danger); color: var(--dangerink); border-color: var(--danger); }
button:disabled { opacity: 0.6; cursor: default; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.confirm { display: flex; flex-direction: column; gap: 8px; }
form { display: flex; flex-direction: column; gap: 10px; }
label { font-weight: 600; }
input {
  font: inherit; font-size: 20px; min-height: 48px; padding: 8px 12px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--card); color: var(--ink);
  text-transform: uppercase; letter-spacing: 0.12em;
}
.status { min-height: 1.5em; }
.lost { color: var(--bad); font-weight: 600; }
.columns { display: flex; flex-direction: column; gap: 4px; }
</style>
</head>
<body>
<header>
  <h1 data-t="title">Loading...</h1>
  <p data-t="intro"></p>
  <p class="warn" data-t="plain_warning"></p>
</header>
<main id="main">
  <section id="pair" hidden>
    <h2 data-t="pair_title"></h2>
    <p class="muted" data-t="pair_help"></p>
    <form id="pair-form" autocomplete="off">
      <label for="code" data-t="code_label"></label>
      <input id="code" name="code" type="text" autocapitalize="characters" autocomplete="off" spellcheck="false" maxlength="40" required>
      <div class="actions"><button id="pair-button" class="primary" type="submit" data-t="pair_button"></button></div>
    </form>
    <p id="pair-status" class="status" role="status" aria-live="polite"></p>
  </section>
  <section id="look" hidden>
    <p id="age" class="muted" role="status" aria-live="polite"></p>
    <p id="lost" class="lost" hidden data-t="lost"></p>
    <section>
      <h2 data-t="running_now"></h2>
      <div id="runs"></div>
    </section>
    <section>
      <h2 data-t="queue"></h2>
      <div id="queue-stop"></div>
      <div id="queue"></div>
    </section>
    <section>
      <h2 data-t="schedules"></h2>
      <div id="schedules"></div>
    </section>
    <p id="stop-status" class="status" role="status" aria-live="polite"></p>
  </section>
</main>
<script nonce="__NONCE__">
(function () {
  "use strict";
  var token = (document.querySelector('meta[name="anka-token"]') || {}).content || "";
  var texts = {};
  var lastOk = 0;
  var failures = 0;
  var paired = false;
  var lastData = null;
  var lastSig = "";
  var confirmKey = "";

  function T(key, values) {
    var text = texts[key] !== undefined ? String(texts[key]) : "";
    if (values) {
      Object.keys(values).forEach(function (name) {
        text = text.split("{" + name + "}").join(String(values[name]));
      });
    }
    return text;
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }

  function $(id) { return document.getElementById(id); }

  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

  function api(method, path, body) {
    var headers = { "Accept": "application/json" };
    var init = { method: method, cache: "no-store", credentials: "same-origin", headers: headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    if (method === "POST") { headers["X-Anka-Token"] = token; }
    return fetch(path, init).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        return { status: res.status, data: data };
      });
    });
  }

  function applyTexts() {
    document.querySelectorAll("[data-t]").forEach(function (node) {
      node.textContent = T(node.getAttribute("data-t"));
    });
  }

  function showPair() {
    paired = false;
    $("look").hidden = true;
    $("pair").hidden = false;
    if (lastOk) { $("pair-status").textContent = T("unpaired"); }
  }

  function showLook() {
    paired = true;
    $("pair").hidden = true;
    $("look").hidden = false;
  }

  function ageLine() {
    if (!lastOk) { $("age").textContent = T("loading"); return; }
    var seconds = Math.max(0, Math.round((Date.now() - lastOk) / 1000));
    $("age").textContent = T("updated_ago", { seconds: seconds });
    $("lost").hidden = failures < 2;
  }

  // One control that asks once more before a stop.
  function stopControl(container, key, question, label, onYes) {
    if (confirmKey === key) {
      var row = el("div", "confirm");
      row.appendChild(el("p", "waiting", question));
      var yes = el("button", "danger", T("confirm"));
      yes.type = "button";
      yes.addEventListener("click", function () { confirmKey = ""; onYes(); });
      var keep = el("button", "", T("keep"));
      keep.type = "button";
      keep.addEventListener("click", function () { confirmKey = ""; render(lastData, true); });
      var actions = el("div", "actions");
      actions.appendChild(yes);
      actions.appendChild(keep);
      row.appendChild(actions);
      container.appendChild(row);
      return;
    }
    var button = el("button", "", label);
    button.type = "button";
    button.addEventListener("click", function () { confirmKey = key; render(lastData, true); });
    container.appendChild(button);
  }

  function stopNow(action, id) {
    $("stop-status").textContent = T("stopping");
    api("POST", "/api/stop", { action: action, id: id }).then(function (r) {
      $("stop-status").textContent = r.data.message || T("stop_failed");
      refresh();
    }).catch(function () {
      $("stop-status").textContent = T("lost");
    });
  }

  function renderRuns(runs) {
    var box = $("runs");
    clear(box);
    if (!runs.length) { box.appendChild(el("p", "muted", T("idle"))); return; }
    runs.forEach(function (run) {
      var card = el("div", "card");
      card.appendChild(el("h3", "", run.title || T("untitled")));
      if (run.current) { card.appendChild(el("p", "", run.current)); }
      if (run.waiting) {
        card.appendChild(el("p", "waiting", T("waiting_for_you")));
        card.appendChild(el("p", "", run.waiting.text));
        card.appendChild(el("p", "muted", T("answer_terminal")));
      }
      if (run.plan && run.plan.length) {
        var list = el("ul", "");
        run.plan.forEach(function (step) {
          list.appendChild(el("li", "", step.step + (step.status ? " (" + step.status + ")" : "")));
        });
        card.appendChild(list);
      }
      if (run.subagents && run.subagents.length) {
        card.appendChild(el("p", "muted", T("subagents")));
        run.subagents.forEach(function (agent) {
          card.appendChild(el("p", "muted", agent.name + " · " + agent.status));
        });
      }
      if (run.changed_count) { card.appendChild(el("p", "muted", T("changed_files", { count: run.changed_count }))); }
      box.appendChild(card);
    });
  }

  var STATUS_TEXT = {
    queued: "waiting", running: "working", succeeded: "done", cancelled: "stopped", failed: "failed"
  };

  function renderQueue(queue) {
    var box = $("queue");
    var stopBox = $("queue-stop");
    clear(box);
    clear(stopBox);
    if (!queue.available) { box.appendChild(el("p", "error", T("queue_unavailable"))); return; }
    var columns = queue.columns || {};
    var any = 0;
    var names = [["waiting", "waiting"], ["working", "working"], ["done", "done"], ["failed", "failed"]];
    names.forEach(function (pair) {
      var tasks = columns[pair[0]] || [];
      any += tasks.length;
      if (!tasks.length) { return; }
      var heading = el("h3", "", T(pair[1]));
      box.appendChild(heading);
      tasks.forEach(function (task) {
        var card = el("div", "card");
        card.appendChild(el("p", "", task.description));
        var meta = el("p", "muted", task.id + " · " + task.attempts);
        card.appendChild(meta);
        var tag = el("span", "tag " + task.status, T(STATUS_TEXT[task.status] || "failed"));
        card.appendChild(tag);
        if (task.status === "succeeded" || task.status === "failed" || task.status === "cancelled") {
          var testKey = task.test === "passed" ? "tests_passed" : task.test === "failed" ? "tests_failed" : "tests_not_run";
          card.appendChild(el("p", "muted", T(testKey)));
        }
        if (task.error) { card.appendChild(el("p", "error", T("error") + ": " + task.error)); }
        if (task.status === "queued" || task.status === "running") {
          stopControl(card, "task:" + task.id, T("stop_task_ask"), T("stop"), function () {
            stopNow("task", task.id);
          });
        }
        box.appendChild(card);
      });
    });
    if (!any) { box.appendChild(el("p", "muted", T("queue_none"))); }
    var active = (columns.waiting || []).length + (columns.working || []).length;
    if (active) {
      stopControl(stopBox, "queue", T("stop_queue_ask"), T("stop_queue_ask"), function () {
        stopNow("queue", "");
      });
    }
  }

  function renderSchedules(items) {
    var box = $("schedules");
    clear(box);
    if (!items.length) { box.appendChild(el("p", "muted", T("schedules_none"))); return; }
    items.forEach(function (item) {
      var card = el("div", "card");
      card.appendChild(el("p", "", item.description));
      card.appendChild(el("p", "muted", T("every", { rule: item.rule })));
      stopControl(card, "schedule:" + item.id, T("stop_repeat_ask"), T("stop"), function () {
        stopNow("schedule", item.id);
      });
      box.appendChild(card);
    });
  }

  function render(data, force) {
    if (!data) { return; }
    lastData = data;
    var sig = JSON.stringify([data.runs, data.queue, data.schedules]) + "|" + confirmKey;
    if (!force && sig === lastSig) { return; }
    lastSig = sig;
    renderRuns(data.runs || []);
    renderQueue(data.queue || { available: false, columns: {} });
    renderSchedules(data.schedules || []);
  }

  function refresh() {
    return api("GET", "/api/look").then(function (r) {
      if (r.status === 401) { showPair(); return; }
      if (r.status !== 200) { throw new Error("status " + r.status); }
      failures = 0;
      lastOk = Date.now();
      showLook();
      render(r.data, false);
    }).catch(function () {
      failures += 1;
    }).then(ageLine);
  }

  $("pair-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var button = $("pair-button");
    button.disabled = true;
    $("pair-status").textContent = T("pair_waiting");
    api("POST", "/pair", { code: $("code").value }).then(function (r) {
      button.disabled = false;
      if (r.status === 200) {
        $("pair-status").textContent = T("pair_done");
        $("code").value = "";
        refresh();
        return;
      }
      $("pair-status").textContent = r.data.message || T("pair_closed");
    }).catch(function () {
      button.disabled = false;
      $("pair-status").textContent = T("lost");
    });
  });

  api("GET", "/api/texts").then(function (r) {
    texts = r.data.texts || {};
    document.documentElement.lang = r.data.lang || "en";
    applyTexts();
    refresh();
    setInterval(refresh, 3000);
    setInterval(ageLine, 1000);
  }).catch(function () {
    failures += 2;
    ageLine();
  });
})();
</script>
</body>
</html>
"""
