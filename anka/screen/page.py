"""
The single static page served by `anka screen`.

Plain HTML, CSS and JavaScript with no CDN and no build step. Data is only
ever written with textContent or createElement, never innerHTML.
"""

SCREEN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Anka Screen</title>
<style>
:root {
  color-scheme: light dark;
  --bg: #f5f6f8; --panel: #ffffff; --text: #1b1f24; --muted: #5b6470;
  --border: #d9dde3; --accent: #0b6bcb; --add: #1a7f37; --del: #cf222e;
  --code-bg: #f0f2f5; --warn: #9a6700;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1216; --panel: #171b21; --text: #e6e9ee; --muted: #9aa4b1;
    --border: #2a313b; --accent: #6cb6ff; --add: #56d364; --del: #ff7b72;
    --code-bg: #0b0e12; --warn: #e3b341;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg); color: var(--text);
}
header {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 12px 20px; border-bottom: 1px solid var(--border); background: var(--panel);
  position: sticky; top: 0; z-index: 1;
}
header h1 { font-size: 16px; margin: 0; }
header .meta { color: var(--muted); font-size: 12px; }
button {
  font: inherit; color: var(--text); background: var(--bg); border: 1px solid var(--border);
  border-radius: 6px; padding: 4px 10px; cursor: pointer;
}
button:hover { border-color: var(--accent); }
main {
  display: grid; gap: 16px; padding: 16px 20px;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
}
section {
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 12px 14px; min-width: 0;
}
section.wide { grid-column: 1 / -1; }
section h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 8px; }
.note { color: var(--muted); font-size: 12px; margin: 4px 0; }
.empty { color: var(--muted); font-style: italic; }
.error { color: var(--del); }
ul { list-style: none; margin: 0; padding: 0; }
li { padding: 6px 0; border-top: 1px solid var(--border); overflow-wrap: anywhere; }
li:first-child { border-top: none; }
.tag {
  display: inline-block; font-size: 11px; padding: 0 6px; border-radius: 4px;
  border: 1px solid var(--border); color: var(--muted); margin-right: 6px;
}
.tag.added, .tag.untracked { color: var(--add); }
.tag.deleted { color: var(--del); }
.tag.modified, .tag.renamed { color: var(--warn); }
.path { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px; }
.muted { color: var(--muted); font-size: 12px; }
details summary { cursor: pointer; }
pre {
  background: var(--code-bg); border: 1px solid var(--border); border-radius: 6px;
  padding: 8px; overflow: auto; max-height: 420px; font-size: 12px; margin: 6px 0 0;
  white-space: pre-wrap; overflow-wrap: anywhere;
}
.diff-add { color: var(--add); }
.diff-del { color: var(--del); }
.diff-hunk { color: var(--accent); }
</style>
</head>
<body>
<header>
  <div>
    <h1>Anka Screen</h1>
    <div class="meta" id="meta">Loading...</div>
  </div>
  <div>
    <span class="muted" id="updated"></span>
    <button type="button" id="refresh">Refresh</button>
  </div>
</header>
<main>
  <section id="plan-panel"><h2>Plan and tasks</h2><div id="plan"></div></section>
  <section id="approvals-panel"><h2>Pending approvals</h2><div id="approvals"></div></section>
  <section class="wide" id="changes-panel"><h2>File changes</h2><div id="changes"></div></section>
  <section id="specs-panel"><h2>Specs</h2><div id="specs"></div></section>
  <section id="tasks-panel"><h2>Recent tasks</h2><div id="tasks"></div></section>
  <section class="wide" id="sessions-panel"><h2>Sessions</h2><div id="sessions"></div></section>
</main>
<script>
(function () {
  "use strict";
  // The access token is the first path segment: /<token>/
  var token = window.location.pathname.split("/").filter(Boolean)[0] || "";
  var base = "/" + encodeURIComponent(token) + "/";

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }

  function empty(text) { return el("div", "empty", text); }

  function setContent(id, nodes) {
    var host = document.getElementById(id);
    while (host.firstChild) { host.removeChild(host.firstChild); }
    nodes.forEach(function (node) { host.appendChild(node); });
  }

  function fetchJson(name) {
    return fetch(base + "api/" + name, { cache: "no-store", credentials: "omit" })
      .then(function (res) {
        if (res.status === 401) { throw new Error("This link is no longer valid. Restart anka screen."); }
        if (!res.ok) { throw new Error("Request failed: " + res.status); }
        return res.json();
      });
  }

  function renderPlan(data) {
    var nodes = [];
    nodes.push(el("p", "note", data.plan && data.plan.note ? data.plan.note : "No plan."));
    setContent("plan", nodes);
    if (data.plan) { setContent("meta", [document.createTextNode(
      (data.workspace_name || "") + " · anka " + (data.anka_version || "") +
      " · " + (data.is_git_repository ? "git repository" : "not a git repository"))]); }
  }

  function renderApprovals(data) {
    var nodes = [];
    if (!data.items || data.items.length === 0) { nodes.push(empty("Nothing is waiting for approval.")); }
    nodes.push(el("p", "note", data.note || ""));
    setContent("approvals", nodes);
  }

  function renderChanges(data) {
    var nodes = [];
    if (!data.is_git_repository) {
      nodes.push(empty("This workspace is not a git repository, so changes cannot be listed."));
    } else if (!data.files.length) {
      nodes.push(empty("No uncommitted changes."));
    } else {
      if (data.truncated) { nodes.push(el("p", "note", "Showing the first files only.")); }
      var list = el("ul");
      data.files.forEach(function (file) {
        var item = el("li");
        item.appendChild(el("span", "tag " + file.status, file.status));
        item.appendChild(el("span", "path", file.path));
        if (file.renamed_from) { item.appendChild(el("div", "muted", "renamed from " + file.renamed_from)); }
        if (file.diff) {
          var details = el("details");
          details.appendChild(el("summary", "muted", "Diff" + (file.diff_truncated ? " (truncated)" : "")));
          var pre = el("pre");
          file.diff.split("\\n").forEach(function (line, index, lines) {
            var cls = "";
            if (line.charAt(0) === "+" && line.indexOf("+++") !== 0) { cls = "diff-add"; }
            else if (line.charAt(0) === "-" && line.indexOf("---") !== 0) { cls = "diff-del"; }
            else if (line.indexOf("@@") === 0) { cls = "diff-hunk"; }
            var span = el("span", cls, line + (index < lines.length - 1 ? "\\n" : ""));
            pre.appendChild(span);
          });
          details.appendChild(pre);
          item.appendChild(details);
        } else if (file.diff_omitted) {
          item.appendChild(el("div", "muted", file.diff_omitted));
        }
        list.appendChild(item);
      });
      nodes.push(list);
    }
    setContent("changes", nodes);
  }

  function renderSpecs(data) {
    var nodes = [];
    if (!data.specs.length) {
      nodes.push(empty("No spec folders found in anka/specs/ or specs/."));
    }
    var list = el("ul");
    data.specs.forEach(function (spec) {
      var item = el("li");
      item.appendChild(el("span", "path", spec.name));
      item.appendChild(el("div", "muted", spec.root + " · " + spec.files.length + " file(s)"));
      spec.documents.forEach(function (doc) {
        var details = el("details");
        details.appendChild(el("summary", "muted", doc.path + (doc.truncated ? " (truncated)" : "")));
        var pre = el("pre");
        pre.textContent = doc.content;
        details.appendChild(pre);
        item.appendChild(details);
      });
      list.appendChild(item);
    });
    if (data.specs.length) { nodes.push(list); }
    setContent("specs", nodes);
  }

  function renderTasks(data) {
    var nodes = [];
    if (!data.recent_tasks.length) { nodes.push(empty("No recent tasks.")); }
    var list = el("ul");
    data.recent_tasks.forEach(function (task) {
      var item = el("li");
      item.appendChild(el("span", "muted", task.timestamp));
      item.appendChild(el("div", "", task.prompt));
      item.appendChild(el("div", "muted", (task.intent_group || "") + " · " + (task.model_name || "")));
      list.appendChild(item);
    });
    if (data.recent_tasks.length) { nodes.push(list); }
    setContent("tasks", nodes);
  }

  function renderSessions(data) {
    var nodes = [];
    if (!data.sessions.length) { nodes.push(empty("No saved sessions.")); }
    var list = el("ul");
    data.sessions.forEach(function (session) {
      var item = el("li");
      item.appendChild(el("span", "path", session.session_id));
      item.appendChild(el("div", "muted",
        (session.model_name || "unknown model") + " · " + session.turn_count + " turn(s) · $" +
        Number(session.total_cost_usd || 0).toFixed(4) + " · " + (session.created_at || "")));
      session.recent_turns.forEach(function (turn) {
        item.appendChild(el("div", "", "- " + turn.prompt));
      });
      list.appendChild(item);
    });
    if (data.sessions.length) { nodes.push(list); }
    setContent("sessions", nodes);
  }

  function load() {
    var names = ["overview", "approvals", "changes", "specs", "sessions"];
    Promise.all(names.map(fetchJson)).then(function (results) {
      var overview = results[0];
      renderPlan(overview);
      renderApprovals(results[1]);
      renderChanges(results[2]);
      renderSpecs(results[3]);
      renderTasks(results[4]);
      renderSessions(results[4]);
      document.getElementById("updated").textContent = "Updated " + new Date().toLocaleTimeString();
    }).catch(function (err) {
      setContent("meta", [el("span", "error", err.message)]);
    });
  }

  document.getElementById("refresh").addEventListener("click", load);
  load();
  setInterval(load, 5000);
})();
</script>
</body>
</html>
"""
