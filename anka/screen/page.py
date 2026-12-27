# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
The single static page served by `anka screen`.

Plain HTML, CSS and JavaScript with no CDN, no build step and no external
requests. Data is only ever written with textContent or createElementNS, never
with markup strings, and no element gets a style attribute: colours are CSS
custom properties in the nonce'd style element. The script and the style carry
a per-response nonce, so no inline code runs without it. Every text comes from
the server (anka/screen/texts.py, translated by the console), so the only text
in this file is the English "Loading..." shown before the first answer.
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
  --bg: #ffffff; --hero: #ffd070; --heroink: #1b1518; --herosub: #5a3a08; --track: #e0a640;
  --line: #e2dcd7; --ink: #1b1518; --sub: #665c56; --good: #1c7038; --bad: #b3261e;
  --add: #e6f5e9; --dele: #fdeae8; --acc: #b8480f; --btn: #1b1518; --btnink: #ffffff;
  --hero-b: #d9432f; --hero-m: #6b5a3c;
  --px-r: #d9432f; --px-o: #ff8c42; --px-y: #ffc857; --px-c: #ffe8c7; --px-b: #ffc857;
  --px-k: #1b1518; --px-w: #ffffff; --px-g: #7fd88f; --px-m: #8a8f98; --px-f: #5c6068;
  --px-x: #ff8d85;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #16120f; --hero: #34180f; --heroink: #fff3e8; --herosub: #e3b9a0; --track: #5b3426;
    --line: #382f28; --ink: #f5ede6; --sub: #b3a59a; --good: #7fd88f; --bad: #ff8d85;
    --add: #16291b; --dele: #331a18; --acc: #ff9a57; --btn: #ffc857; --btnink: #1b1518;
    --hero-b: #ffc857; --hero-m: #8a8f98;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; }
body {
  background: var(--bg); color: var(--ink);
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  overflow-wrap: anywhere;
}
a { color: var(--acc); }
:focus-visible { outline: 2px solid var(--acc); outline-offset: 2px; border-radius: 3px; }
.skip { position: absolute; left: -9999px; top: 0; background: var(--bg); color: var(--ink); padding: 4px 8px; }
.skip:focus { left: 8px; top: 8px; z-index: 2; }

/* Hero band: the top bar, then what is running now */
.band {
  background: var(--hero); color: var(--heroink);
  padding: 0 clamp(16px, 4vw, 48px) 28px;
}
.topbar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px 20px;
  padding: 14px 0; min-width: 0;
}
.brand { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; min-width: 0; }
.logo { font: 700 18px/1.2 var(--mono); }
.ws { font-size: 15px; font-weight: 600; }
.sub { font-size: 14px; color: var(--herosub); }
.stamp { margin-left: auto; font-size: 14px; color: var(--herosub); }
.stamp.failed { color: var(--heroink); font-weight: 600; }
.now { display: flex; flex-direction: column; gap: 26px; padding-top: 16px; }
.stack { display: flex; flex-direction: column; gap: 26px; }
.hero {
  display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between;
  gap: 20px 48px;
}
.hero.idle { align-items: center; gap: 16px 28px; }
.hero.idle .hero-main { flex-basis: 260px; }
.doing { display: flex; align-items: center; gap: 14px; min-width: 0; }
.hero-main { flex: 1 1 min(420px, 100%); min-width: 0; display: flex; flex-direction: column; gap: 14px; }
h1 {
  margin: 0; font-size: clamp(24px, 3vw, 34px); line-height: 1.1;
  letter-spacing: -0.02em; text-wrap: balance;
}
.lede { margin: 0; font-size: 17px; line-height: 1.5; max-width: 56ch; color: var(--herosub); }
.nowline { min-width: 0; font-size: 19px; line-height: 1.4; }
.target { font: 15px/1.4 var(--mono); color: var(--herosub); }
.ask {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 14px; min-width: 0;
  background: var(--btn); color: var(--btnink); padding: 10px 14px; font-size: 17px; max-width: 100%;
}
.ask span { font-size: 15px; }
.facts { display: flex; flex-wrap: wrap; gap: 10px 28px; margin: 0; }
.facts dt { font-size: 13px; color: var(--herosub); }
.facts dd {
  margin: 0; font: 600 16px/1.4 var(--mono); font-variant-numeric: tabular-nums;
}
.bird { display: block; flex: none; max-width: 100%; height: auto; }
.hero-bird { --px-b: var(--hero-b); --px-y: var(--hero-b); --px-m: var(--hero-m); }
.bird .f1 { display: none; }
.bird.flip .f0 { display: none; }
.bird.flip .f1 { display: inline; }
.px-r { fill: var(--px-r); } .px-o { fill: var(--px-o); } .px-y { fill: var(--px-y); }
.px-c { fill: var(--px-c); } .px-b { fill: var(--px-b); } .px-k { fill: var(--px-k); }
.px-w { fill: var(--px-w); } .px-g { fill: var(--px-g); } .px-m { fill: var(--px-m); }
.px-f { fill: var(--px-f); } .px-x { fill: var(--px-x); }
.set-0 { --px-o: #2ec4b6; --px-r: #0f7c8c; --px-c: #f4f1de; }
.set-1 { --px-o: #5aa9ff; --px-r: #3a5bd9; --px-c: #eef6ff; }
.set-2 { --px-o: #ff6f91; --px-r: #b14aed; --px-c: #ffe3ec; }

/* What runs: plan track, sub-agents, other runs */
.track {
  list-style: none; margin: 0; padding: 0; display: grid; min-width: 0;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 16px 6px;
}
.track.many { grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); }
.step { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.bar { position: relative; height: 8px; background: var(--track); overflow: hidden; }
.step.done .bar { background: var(--heroink); }
.bar i { display: none; position: absolute; left: 0; top: 0; bottom: 0; width: 50%; background: var(--btn); }
.step.current .bar i { display: block; }
.step-name { margin-top: 6px; font-size: 15px; line-height: 1.35; overflow-wrap: anywhere; }
.step.current .step-name { font-weight: 700; }
.step-word { font-size: 13px; color: var(--herosub); }
.track.many .step-name { font-size: 13px; }
.more { font-size: 13px; color: var(--herosub); align-self: center; }
.agents {
  list-style: none; margin: 0; padding: 0; display: grid; min-width: 0;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px 28px;
}
.agents li { display: flex; align-items: center; gap: 12px; min-width: 0; }
.agent-name { font-size: 15px; font-weight: 600; overflow-wrap: anywhere; }
.agent-sub { font-size: 14px; color: var(--herosub); overflow-wrap: anywhere; }
.sub-bird { --px-b: var(--hero-b); display: block; flex: none; height: 24px; width: auto; }
.others { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--track); }
.others li {
  display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: baseline;
  padding: 10px 0; border-bottom: 1px solid var(--track); min-width: 0;
}
.others h3 { margin: 0; font-size: 16px; font-weight: 600; overflow-wrap: anywhere; }
.others .muted { color: var(--herosub); }
.money { font: 14px/1.4 var(--mono); font-variant-numeric: tabular-nums; }

/* Below the band */
main {
  padding: 36px clamp(16px, 4vw, 48px) 48px; display: flex; flex-direction: column; gap: 40px;
}
.split { display: flex; flex-wrap: wrap; gap: 36px 56px; }
.split > section { min-width: 0; }
.split > .a { flex: 3 1 300px; }
.split > .b { flex: 2 1 300px; }
.phead {
  display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
  gap: 4px 16px; margin-bottom: 12px;
}
.phead h2 { margin: 0; font-size: 21px; letter-spacing: -0.01em; }
.phead .count { font-size: 14px; color: var(--sub); }
.list { list-style: none; margin: 0; padding: 0; }
.list > li { border-top: 1px solid var(--line); min-width: 0; }
.note { margin: 0; padding: 16px 0; border-top: 1px solid var(--line); font-size: 15px; line-height: 1.5; color: var(--sub); }
.muted { color: var(--sub); font-size: 14px; overflow-wrap: anywhere; }
.error { color: var(--bad); }
code { font-family: var(--mono); }

/* Changes */
details > summary { cursor: pointer; list-style: none; }
details > summary::-webkit-details-marker { display: none; }
details > summary::before { content: "\\25B8"; display: inline-block; width: 1.2em; color: var(--sub); }
details[open] > summary::before { content: "\\25BE"; }
.file > summary {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px;
  min-height: 44px; padding: 8px 0;
}
.fname { flex: 1 1 200px; min-width: 0; font: 15px/1.4 var(--mono); overflow-wrap: anywhere; }
.fstatus { font-size: 13px; color: var(--sub); }
.cnt-add { font: 14px/1.4 var(--mono); color: var(--good); }
.cnt-del { font: 14px/1.4 var(--mono); color: var(--bad); }
.diff {
  overflow: auto; max-width: 100%; border: 1px solid var(--line); margin: 2px 0 14px;
  padding: 8px 0; font: 14px/1.65 var(--mono); white-space: pre;
}
.dl { display: block; min-width: max-content; padding-right: 12px; }
.dl .n { display: inline-block; width: 44px; padding-right: 12px; text-align: right; color: var(--sub); }
.dl .s { display: inline-block; width: 16px; }
.dl.add { background: var(--add); } .dl.add .s { color: var(--good); }
.dl.del { background: var(--dele); } .dl.del .s { color: var(--bad); }
.dl.hunk { color: var(--sub); }

/* Task queue */
.task { display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 2px 14px; padding: 13px 0; }
.tword { font-size: 14px; line-height: 1.6; font-weight: 600; }
.st-running { color: var(--acc); } .st-queued { color: var(--sub); }
.st-done { color: var(--good); } .st-failed { color: var(--bad); }
.ttitle { font-size: 16px; line-height: 1.4; overflow-wrap: anywhere; }
.tsub { font-size: 14px; color: var(--sub); overflow-wrap: anywhere; }
.terr { font-size: 14px; color: var(--bad); overflow-wrap: anywhere; }

/* Specs */
.spec { display: flex; flex-direction: column; gap: 10px; padding: 14px 0; border-top: 1px solid var(--line); min-width: 0; }
.spec h3 { margin: 0; font-size: 16px; font-weight: 600; overflow-wrap: anywhere; }
.squares { display: flex; flex-wrap: wrap; gap: 4px; }
.sq { width: 18px; height: 18px; background: var(--line); }
.sq.on { background: var(--good); }
progress {
  width: 100%; height: 8px; appearance: none; -webkit-appearance: none; border: 0;
  background: var(--line); overflow: hidden; margin: 4px 0 2px;
}
progress::-webkit-progress-bar { background: var(--line); }
progress::-webkit-progress-value { background: var(--good); }
progress::-moz-progress-bar { background: var(--good); }
.spec .note { padding: 0; border: 0; }

/* Sessions */
.session > summary {
  display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 4px 14px;
  align-items: baseline; padding: 12px 0;
}
.session > summary::before { display: none; }
.session-title { font-size: 16px; overflow-wrap: anywhere; }
.session-when { font-size: 14px; color: var(--sub); white-space: nowrap; }
.session-turns { list-style: none; margin: 0; padding: 0 0 12px 0; }
.session-turns li { font-size: 14px; color: var(--sub); padding: 2px 0 2px 1.2em; overflow-wrap: anywhere; }

@media (max-width: 600px) {
  .stamp { margin-left: 0; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; animation: none !important; }
}
</style>
</head>
<body>
<a class="skip" href="#content"></a>
<header class="band">
  <div class="topbar">
    <div class="brand">
      <span class="logo">anka</span>
      <span id="meta">Loading...</span>
    </div>
    <div class="stamp" id="updated" role="status" aria-live="polite"></div>
  </div>
  <section class="now" id="live"></section>
</header>
<main id="content">
  <div class="split">
    <section class="a" id="changes-panel"><div id="changes"></div></section>
    <section class="b" id="queue-panel"><div id="queue"></div></section>
  </div>
  <div class="split">
    <section class="a" id="sessions-panel"><div id="sessions"></div></section>
    <section class="b" id="specs-panel"><div id="specs"></div></section>
  </div>
</main>
<script nonce="__NONCE__">
(function () {
  "use strict";
  // The access token is the first path segment: /<token>/
  var token = window.location.pathname.split("/").filter(Boolean)[0] || "";
  var base = "/" + encodeURIComponent(token) + "/";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var lang = "en";
  var texts = {};
  var busy = false;
  var last = {};
  var lastOk = 0;
  var errorKey = "";
  var changesShown = false;
  var flip = false;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Text from the server, with its {fields} filled in.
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

  function note(text) { return el("p", "note", text); }

  function phead(title, countNode) {
    var head = el("div", "phead");
    head.appendChild(el("h2", "", title));
    if (countNode) { head.appendChild(countNode); }
    return head;
  }

  function countText(text) { return el("span", "count", text); }

  // Dates and money in the language of the console.
  function locale() { return { en: "en-US", pt: "pt-BR", zh: "zh-CN" }[lang] || lang; }

  function ago(stamp) {
    var time = Date.parse(stamp);
    if (isNaN(time) || !window.Intl || !Intl.RelativeTimeFormat) { return ""; }
    var format = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
    var seconds = (time - Date.now()) / 1000;
    var units = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400],
      ["hour", 3600], ["minute", 60]];
    for (var i = 0; i < units.length; i++) {
      if (Math.abs(seconds) >= units[i][1]) {
        return format.format(Math.trunc(seconds / units[i][1]), units[i][0]);
      }
    }
    return format.format(Math.round(seconds), "second");
  }

  // The time since a moment, kept right by tick() while the panel stays as it is.
  function agoNode(cls, stamp) {
    var node = el("span", cls, ago(stamp));
    node.dataset.ago = stamp || "";
    return node;
  }

  function money(value) {
    var amount = Number(value || 0);
    var digits = (amount >= 0.1 || amount === 0) ? 2 : 4;
    return "$" + amount.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }

  function elapsed(startedAt) {
    var time = Date.parse(startedAt);
    if (isNaN(time)) { return ""; }
    var total = Math.max(0, Math.floor((Date.now() - time) / 1000));
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var seconds = total % 60;
    function two(number) { return (number < 10 ? "0" : "") + number; }
    // Digits alone read the same in every language.
    return (hours ? hours + ":" + two(minutes) : String(minutes)) + ":" + two(seconds);
  }

  function statusWord(status) {
    var key = status === "done" ? "succeeded" : status;
    return T("st_" + key) || status;
  }

  function planState(status) {
    var text = String(status || "").toLowerCase();
    if (/done|complete|finish|succeed/.test(text)) { return "done"; }
    if (/progress|running|doing|current|active/.test(text)) { return "current"; }
    return "pending";
  }

  function planWord(state) {
    return T(state === "done" ? "done" : state === "current" ? "in_progress" : "to_do");
  }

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
        if (res.status === 401) {
          var expired = new Error("expired");
          expired.expired = true;
          throw expired;
        }
        if (!res.ok) { throw new Error("status " + res.status); }
        return res.json();
      });
  }

  // ----- the bird: the pixel picture from anka/cli/ui/mascot.py ------------

  var BODY = ["...rr...", ".oooooo.", ".LLooRR.", "roobboor", ".occcco.", "..b..b.."];
  var EYES = { open: ["wk", "kw"], shut: ["ok", "ko"] };
  var PROPS = {
    bolt: [["..yy", ".yy", "yyyy", "..y", ".y"], ["..oo", ".oo", "oooo", "..o", ".o"]],
    hourglass: [["..mmm", "...m", "..mmm"], ["..mmm", "...f", "..fff"]],
    book: [["", "ww.ww", "wmwmw", "wmbmw", "wwbww"], ["", "w...w", "wmwmw", "wmbmw", "wwbww"]],
    lens: [[".yy", "y..y", "y..y", ".yy", "....y"], ["..yy", ".y..y", ".y..y", "..yy", "...y"]],
    pencil: [["...r", "..y", ".y", "b", "", "m"], ["....r", "...y", "..y", ".b", "", "mm"]],
    dots: [["", "", "", "y.f.f"], ["", "", "", "f.y.f"]]
  };
  var MOODS = {
    sleep: { eyes: "shut", props: null },
    calm: { eyes: "open", props: null },
    wait: { eyes: "shut", props: PROPS.hourglass },
    run: { eyes: "open", props: PROPS.bolt },
    read: { eyes: "open", props: PROPS.book },
    search: { eyes: "open", props: PROPS.lens },
    write: { eyes: "open", props: PROPS.pencil },
    think: { eyes: "open", props: PROPS.dots }
  };
  var MOOD_OF = {
    run_command: "run", start_program: "run", watch_program: "run",
    read_file: "read", read_batch: "read", list_files: "read", code_map: "read", read_program: "read",
    search: "search", web_search: "search",
    edit_file: "write", edit_files: "write", rewrite_code: "write", write_file: "write", delete_file: "write", apply_delegated: "write"
  };

  function moodOf(run) {
    if (run.waiting) { return "wait"; }
    if (!run.current_tool) { return "think"; }
    return MOOD_OF[run.current_tool] || "think";
  }

  function paintRow(group, row, x0, y) {
    for (var i = 0; i < row.length; i++) {
      var letter = row.charAt(i);
      if (letter === ".") { continue; }
      var rect = document.createElementNS(SVG_NS, "rect");
      rect.setAttribute("x", x0 + i);
      rect.setAttribute("y", y);
      rect.setAttribute("width", "1.02");
      rect.setAttribute("height", "1.02");
      rect.setAttribute("class", "px px-" + letter);
      group.appendChild(rect);
    }
  }

  function drawFrame(group, eyes, prop) {
    var pair = EYES[eyes];
    BODY.forEach(function (row, y) {
      paintRow(group, row.replace("LL", pair[0]).replace("RR", pair[1]), 0, y);
    });
    if (prop) {
      prop.forEach(function (row, y) { paintRow(group, row, 9, y); });
    }
  }

  // A bird picture with two frames; only the hero birds switch between them.
  function drawBird(mood, set, label, hero) {
    var look = MOODS[mood] || MOODS.think;
    var width = look.props ? 14 : 8;
    var px = hero ? (mood === "sleep" ? 9 : 6) : 4;
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " 6");
    svg.setAttribute("width", width * px);
    svg.setAttribute("height", 6 * px);
    svg.setAttribute("shape-rendering", "crispEdges");
    var cls = "bird " + (hero ? "hero-bird" : "sub-bird");
    if (set !== null && set !== undefined) { cls += " set-" + set; }
    if (hero && flip) { cls += " flip"; }
    svg.setAttribute("class", cls);
    if (label) {
      svg.setAttribute("role", "img");
      svg.setAttribute("aria-label", label);
    } else {
      svg.setAttribute("aria-hidden", "true");
    }
    for (var f = 0; f < 2; f++) {
      var group = document.createElementNS(SVG_NS, "g");
      group.setAttribute("class", "f" + f);
      drawFrame(group, look.eyes, look.props ? look.props[f % look.props.length] : null);
      svg.appendChild(group);
    }
    return svg;
  }

  function animate() {
    if (document.hidden) { return; }
    flip = !flip;
    document.querySelectorAll(".hero-bird").forEach(function (svg) {
      svg.classList.toggle("flip", flip);
    });
  }

  // ----- the hero band ------------------------------------------------------

  function actionOf(run) {
    if (run.waiting) { return { text: T("waiting"), target: "" }; }
    if (run.current_tool) {
      return { text: T("action." + run.current_tool) || run.current_tool, target: run.current_target || "" };
    }
    return { text: run.current_label || T("thinking"), target: "" };
  }

  function nowLine(action) {
    var line = el("div", "nowline");
    line.appendChild(el("strong", "", action.text));
    if (action.target) {
      line.appendChild(document.createTextNode(" "));
      line.appendChild(el("span", "target", action.target));
    }
    return line;
  }

  function askBox(waiting) {
    var box = el("div", "ask");
    box.setAttribute("role", "status");
    box.appendChild(el("strong", "", T("waiting")));
    var detail = waiting.text || waiting.about;
    if (detail) { box.appendChild(el("span", "", detail)); }
    box.appendChild(el("span", "", T("answer_terminal")));
    return box;
  }

  function fact(list, label, valueNode) {
    var wrap = el("div");
    wrap.appendChild(el("dt", "", label));
    wrap.appendChild(valueNode);
    list.appendChild(wrap);
  }

  function factsOf(run) {
    var list = el("dl", "facts");
    var clock = el("dd", "", elapsed(run.started_at));
    clock.dataset.started = run.started_at;
    fact(list, T("elapsed"), clock);
    fact(list, T("spend"), el("dd", "", money(run.cost_usd)));
    fact(list, T("model"), el("dd", "", run.model || "-"));
    fact(list, T("mode"), el("dd", "", T("mode." + run.mode) || run.mode || "-"));
    return list;
  }

  function planTrack(plan) {
    var list = el("ol", "track" + (plan.length > 8 ? " many" : ""));
    list.setAttribute("aria-label", T("plan"));
    plan.slice(0, 12).forEach(function (step) {
      var state = planState(step.status);
      var item = el("li", "step " + state);
      var bar = el("div", "bar");
      bar.appendChild(el("i"));
      item.appendChild(bar);
      item.appendChild(el("div", "step-name", step.step));
      item.appendChild(el("div", "step-word", planWord(state)));
      list.appendChild(item);
    });
    if (plan.length > 12) {
      list.appendChild(el("li", "more", T("more", { n: plan.length - 12 })));
    }
    return list;
  }

  function agentList(agents) {
    var list = el("ul", "agents");
    list.setAttribute("aria-label", T("subagents"));
    agents.forEach(function (agent, index) {
      var item = el("li");
      var running = agent.status === "running";
      item.appendChild(drawBird(running ? "calm" : "sleep", index % 3, null, false));
      var text = el("div");
      text.appendChild(el("div", "agent-name", agent.task || agent.name));
      text.appendChild(el("div", "agent-sub", (agent.task && agent.name !== "agent" ? agent.name + " · " : "") + statusWord(agent.status)));
      item.appendChild(text);
      list.appendChild(item);
    });
    return list;
  }

  function heroRun(run) {
    var action = actionOf(run);
    var stack = el("div", "stack");
    var hero = el("div", "hero");
    var main = el("div", "hero-main");
    main.appendChild(el("h1", "", run.title || T("untitled")));
    // The bird stands next to the words that say what it is doing.
    var doing = el("div", "doing");
    doing.appendChild(drawBird(moodOf(run), null, null, true));
    doing.appendChild(run.waiting ? askBox(run.waiting) : nowLine(action));
    main.appendChild(doing);
    hero.appendChild(main);
    hero.appendChild(factsOf(run));
    stack.appendChild(hero);
    if (run.plan.length) { stack.appendChild(planTrack(run.plan)); }
    if (run.subagents.length) { stack.appendChild(agentList(run.subagents)); }
    return stack;
  }

  function otherRuns(runs) {
    var list = el("ul", "others");
    list.setAttribute("aria-label", T("other_runs"));
    runs.forEach(function (run) {
      var action = actionOf(run);
      var item = el("li");
      item.appendChild(el("h3", "", run.title || T("untitled")));
      item.appendChild(el("span", "muted", action.text + (action.target ? " " + action.target : "")));
      item.appendChild(el("span", "money", money(run.cost_usd)));
      list.appendChild(item);
    });
    return list;
  }

  function idleHero() {
    var hero = el("div", "hero idle");
    hero.appendChild(drawBird("sleep", null, T("resting"), true));
    var main = el("div", "hero-main");
    main.appendChild(el("h1", "", T("idle_title")));
    main.appendChild(el("p", "lede", T("idle_text")));
    hero.appendChild(main);
    return hero;
  }

  function buildLive(data) {
    if (!data.runs.length) { return [idleHero()]; }
    var nodes = [heroRun(data.runs[0])];
    if (data.runs.length > 1) { nodes.push(otherRuns(data.runs.slice(1))); }
    return nodes;
  }

  // ----- changes ----------------------------------------------------------

  // Lines of one diff with numbers taken from the @@ headers.
  function diffRows(text) {
    var rows = [];
    var started = false;
    var oldLine = 0;
    var newLine = 0;
    function row(kind, number, sign, body) {
      var node = el("span", "dl " + kind);
      node.appendChild(el("span", "n", number));
      node.appendChild(el("span", "s", sign));
      node.appendChild(document.createTextNode(body));
      return node;
    }
    text.split("\\n").forEach(function (line) {
      if (line.indexOf("@@") === 0) {
        var parts = line.split(" ");
        oldLine = parseInt(parts[1].slice(1), 10) || 0;
        newLine = parseInt(parts[2].slice(1), 10) || 0;
        // The numbers say where the lines are; only a gap between two places needs a mark.
        if (started) { rows.push(el("span", "dl hunk", "\\u22ef")); }
        started = true;
        return;
      }
      if (!started || line === "" || line.charAt(0) === "\\\\") { return; }
      var sign = line.charAt(0);
      var body = line.slice(1);
      if (sign === "+") { rows.push(row("add", newLine, "+", body)); newLine++; }
      else if (sign === "-") { rows.push(row("del", oldLine, "-", body)); oldLine++; }
      else { rows.push(row("ctx", newLine, " ", body)); oldLine++; newLine++; }
    });
    return rows;
  }

  function fileStatus(status) {
    return T("fs_" + (status === "untracked" ? "added" : status)) || status;
  }

  function buildChanges(data) {
    var first = !changesShown;
    changesShown = true;
    var title = T("changes");
    if (!data.is_git_repository) { return [phead(title), note(T("changes_no_repo"))]; }
    if (!data.files.length) { return [phead(title), note(T("changes_none"))]; }
    var added = 0;
    var removed = 0;
    data.files.forEach(function (file) { added += file.additions; removed += file.deletions; });
    var count = el("span", "count");
    count.appendChild(document.createTextNode(T(data.total_files === 1 ? "file_one" : "file_many", { count: data.total_files })));
    if (added) { count.appendChild(document.createTextNode(" ")); count.appendChild(el("span", "cnt-add", "+" + added)); }
    if (removed) { count.appendChild(document.createTextNode(" ")); count.appendChild(el("span", "cnt-del", "\\u2212" + removed)); }
    var nodes = [phead(title, count)];
    if (data.truncated) { nodes.push(note(T("showing_first"))); }
    var list = el("ul", "list");
    data.files.forEach(function (file, index) {
      var item = el("li");
      var details = el("details", "file");
      details.dataset.key = "chg:" + file.path;
      if (first && index === 0) { details.open = true; }
      var summary = el("summary");
      summary.dataset.key = details.dataset.key + "#s";
      summary.appendChild(el("span", "fname", file.path));
      summary.appendChild(el("span", "fstatus", fileStatus(file.status)));
      if (file.additions) { summary.appendChild(el("span", "cnt-add", "+" + file.additions)); }
      if (file.deletions) { summary.appendChild(el("span", "cnt-del", "\\u2212" + file.deletions)); }
      details.appendChild(summary);
      if (file.renamed_from) { details.appendChild(el("div", "muted", T("renamed_from", { name: file.renamed_from }))); }
      if (file.diff) {
        var diff = el("div", "diff");
        diff.dataset.scrollKey = details.dataset.key;
        diffRows(file.diff).forEach(function (node) { diff.appendChild(node); });
        details.appendChild(diff);
        if (file.diff_truncated) { details.appendChild(el("div", "muted", T("diff_cut"))); }
      } else if (file.status === "deleted") {
        details.appendChild(el("div", "muted", T("deleted_file")));
      } else if (file.status === "added" || file.status === "untracked") {
        details.appendChild(el("div", "muted", T("new_file")));
      } else {
        details.appendChild(el("div", "muted", T("diff_omitted")));
      }
      item.appendChild(details);
      list.appendChild(item);
    });
    nodes.push(list);
    return nodes;
  }

  // ----- task queue -------------------------------------------------------

  function taskClass(status) {
    if (status === "running") { return "st-running"; }
    if (status === "queued") { return "st-queued"; }
    if (status === "failed") { return "st-failed"; }
    return "st-done";
  }

  function newestFirst(a, b) {
    var x = a.finished_at || a.created_at || "";
    var y = b.finished_at || b.created_at || "";
    return x < y ? 1 : x > y ? -1 : 0;
  }

  function buildQueue(data) {
    var columns = data.columns;
    var counts = el("span", "count", T("queue_count", { waiting: columns.waiting.length, running: columns.working.length }));
    var nodes = [phead(T("queue"), counts)];
    if (!data.available && data.note) { nodes.push(el("p", "error", T("queue_bad") + " " + data.note)); }
    var finished = columns.done.concat(columns.failed).sort(newestFirst).slice(0, 5);
    var rows = columns.working.concat(columns.waiting, finished);
    if (!rows.length) { nodes.push(note(T("queue_none"))); return nodes; }
    var list = el("ul", "list");
    rows.forEach(function (task) {
      var item = el("li");
      var grid = el("div", "task");
      grid.appendChild(el("span", "tword " + taskClass(task.status), statusWord(task.status)));
      var main = el("div");
      main.appendChild(el("div", "ttitle", task.description));
      var meta = [];
      if (task.attempts) { meta.push(T("attempts", { n: task.attempts })); }
      if (task.budget_usd) { meta.push(T("budget", { amount: money(task.budget_usd) })); }
      if (task.repeated) { meta.push(T("repeated")); }
      var under = el("div", "tsub");
      under.appendChild(agoNode("", task.finished_at || task.created_at));
      if (meta.length) { under.appendChild(document.createTextNode(" · " + meta.join(" · "))); }
      main.appendChild(under);
      if (task.error && task.status === "failed") { main.appendChild(el("div", "terr", task.error)); }
      grid.appendChild(main);
      item.appendChild(grid);
      list.appendChild(item);
    });
    nodes.push(list);
    return nodes;
  }

  // ----- specs ------------------------------------------------------------

  function specBlock(spec) {
    var block = el("div", "spec");
    block.appendChild(el("h3", "", spec.name));
    if (spec.relative) { block.appendChild(el("div", "muted", spec.relative)); }
    if (spec.error) {
      block.appendChild(el("div", "error", spec.error));
    } else if (spec.total) {
      block.appendChild(el("div", "muted", T("steps_done", { done: spec.done, total: spec.total })));
      if (spec.tasks.length && spec.tasks.length <= 40) {
        var squares = el("div", "squares");
        squares.setAttribute("role", "img");
        squares.setAttribute("aria-label", T("steps_done", { done: spec.done, total: spec.total }));
        spec.tasks.forEach(function (task) { squares.appendChild(el("span", task.done ? "sq on" : "sq")); });
        block.appendChild(squares);
      } else {
        var bar = el("progress");
        bar.max = Math.max(spec.total, 1);
        bar.value = Math.min(spec.done, Math.max(spec.total, 1));
        bar.setAttribute("aria-label", spec.name);
        block.appendChild(bar);
      }
      var next = spec.tasks.filter(function (task) { return !task.done; })[0];
      if (next) { block.appendChild(note(T("next") + ": " + next.number + ". " + next.title)); }
    } else {
      block.appendChild(el("div", "muted", T("progress_none")));
    }
    if (spec.missing.length) { block.appendChild(el("div", "muted", T("missing") + ": " + spec.missing.join(", "))); }
    if (!spec.tasks.length && !spec.error) { block.appendChild(el("div", "muted", T("no_checkboxes"))); }
    spec.documents.forEach(function (doc) {
      var details = el("details");
      details.dataset.key = "doc:" + spec.name + "/" + doc.file;
      details.appendChild(el("summary", "muted", doc.file + (doc.truncated ? " · " + T("diff_cut") : "")));
      var pre = el("pre", "diff");
      pre.dataset.scrollKey = details.dataset.key;
      pre.textContent = doc.content;
      details.appendChild(pre);
      block.appendChild(details);
    });
    return block;
  }

  function buildSpecs(data) {
    var nodes = [phead(T("specs"))];
    if (!data.specs.length) { nodes.push(note(T("specs_none"))); return nodes; }
    data.specs.forEach(function (spec) { nodes.push(specBlock(spec)); });
    return nodes;
  }

  // ----- sessions ---------------------------------------------------------

  function buildSessions(data) {
    var nodes = [phead(T("sessions"), countText(T("total", { amount: money(data.total_cost_usd) })))];
    if (!data.sessions.length) { nodes.push(note(T("sessions_none"))); return nodes; }
    var list = el("ul", "list");
    data.sessions.forEach(function (session) {
      var item = el("li");
      var details = el("details", "session");
      details.dataset.key = "ses:" + session.session_id;
      var summary = el("summary");
      summary.dataset.key = details.dataset.key + "#s";
      summary.appendChild(el("span", "session-title", session.title || T("untitled")));
      summary.appendChild(agoNode("session-when", session.updated_at));
      summary.appendChild(el("span", "money", money(session.total_cost_usd)));
      details.appendChild(summary);
      var turns = el("ul", "session-turns");
      session.recent_turns.forEach(function (turn) { turns.appendChild(el("li", "", turn.prompt)); });
      if (session.recent_turns.length) {
        var label = el("div", "muted", T("recent"));
        details.appendChild(label);
      }
      details.appendChild(turns);
      item.appendChild(details);
      list.appendChild(item);
    });
    nodes.push(list);
    return nodes;
  }

  // ----- top bar, stamp and the refresh loop -----------------------------

  function setMeta(overview) {
    var meta = document.getElementById("meta");
    meta.textContent = "";
    meta.appendChild(el("span", "ws", overview.workspace_name));
    meta.appendChild(document.createTextNode(" "));
    var parts = [T("version", { version: overview.anka_version }),
      overview.is_git_repository ? T("git") : T("no_git")];
    if (overview.last_task && overview.last_task.requests.length) {
      parts.push(T("last_task") + ": " + overview.last_task.requests[overview.last_task.requests.length - 1]);
    }
    meta.appendChild(el("span", "sub", parts.join(" · ")));
  }

  function showStamp() {
    var node = document.getElementById("updated");
    if (errorKey) {
      node.className = "stamp failed";
      node.textContent = T(errorKey);
      return;
    }
    node.className = "stamp";
    if (!lastOk) { node.textContent = ""; return; }
    var seconds = (Date.now() - lastOk) / 1000;
    node.textContent = seconds < 10 ? T("updated_just") : T("updated_with", { when: ago(new Date(lastOk).toISOString()) });
  }

  function tick() {
    document.querySelectorAll("[data-started]").forEach(function (node) {
      node.textContent = elapsed(node.dataset.started);
    });
    document.querySelectorAll("[data-ago]").forEach(function (node) {
      var text = ago(node.dataset.ago);
      if (node.textContent !== text) { node.textContent = text; }
    });
    showStamp();
  }

  function load() {
    if (busy || document.hidden) { return; }
    busy = true;
    var names = ["overview", "live", "queue", "changes", "specs", "sessions"];
    Promise.all(names.map(fetchJson)).then(function (r) {
      lang = /^[a-z]{2}$/.test(r[0].language) ? r[0].language : "en";
      texts = r[0].texts || {};
      document.documentElement.lang = lang;
      document.querySelector(".skip").textContent = T("skip");
      document.getElementById("live").setAttribute("aria-label", T("live"));
      errorKey = "";
      lastOk = Date.now();
      setMeta(r[0]);
      paint("live", r[1], buildLive);
      paint("queue", r[2], buildQueue);
      paint("changes", r[3], buildChanges);
      paint("specs", r[4], buildSpecs);
      paint("sessions", r[5], buildSessions);
      showStamp();
    }).catch(function (err) {
      // The last content stays on screen; the top bar says what went wrong.
      errorKey = err && err.expired ? "expired" : "server_gone";
      showStamp();
    }).then(function () { busy = false; });
  }

  load();
  setInterval(load, 2000);
  setInterval(tick, 1000);
  if (!reduceMotion) { setInterval(animate, 500); }
})();
</script>
</body>
</html>
"""
