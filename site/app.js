"use strict";
// paperlog front end. No framework, no build step. All text goes through textContent.

const TABS = [
  ["today", "today"], ["classics", "must-reads"], ["paths", "start here"], ["saved", "saved"],
];
const LS = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("paperlog." + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("paperlog." + k, JSON.stringify(v)); } catch { /* private mode */ } },
};

const state = {
  data: null,
  tab: (TABS.find(t => t[0] === location.hash.slice(1)) || [LS.get("tab", "today")])[0],
  fields: new Set(LS.get("fields", ["ml", "os", "sec"])),
  range: LS.get("range", "all"),          // must-reads: "all" | "rising"
  read: new Set(LS.get("read", [])),
  saved: new Set(LS.get("saved", [])),
  open: {},                                // per-section "show more" state
};

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("aria-")) { el.setAttribute(k, String(!!v)); continue; }
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}

function persist() {
  LS.set("tab", state.tab); LS.set("fields", [...state.fields]); LS.set("range", state.range);
  LS.set("read", [...state.read]); LS.set("saved", [...state.saved]);
}

const fmt = n => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : String(n);
const scholar = t => "https://scholar.google.com/scholar?q=" + encodeURIComponent(t);
const safeUrl = u => (typeof u === "string" && /^https?:\/\//.test(u)) ? u : null;

function card(p, { mode, why, level, tag = "article" } = {}) {
  const meta = [p.authors, p.venue, p.year, mode === "classic" || mode === "rising" ? fmt(p.citations) + " citations" : null,
                p.upvotes ? "▲ " + p.upvotes : null].filter(Boolean).join(" · ");
  const isRead = state.read.has(p.id), isSaved = state.saved.has(p.id);
  const pdf = safeUrl(p.pdf), url = safeUrl(p.url);
  const el = h(tag, { class: "card" + (isRead ? " read" : "") },
    h("header", { class: "ch" },
      h("h3", {}, level ? h("span", { class: "badge " + level }, level) : null,
        url ? h("a", { href: url, target: "_blank", rel: "noopener" }, p.title) : p.title),
      h("p", { class: "meta" }, meta)),
    why ? h("p", { class: "why" }, why) : null,
    p.gist ? h("p", { class: "gist" }, p.gist) : null,
    p.abstract && p.abstract.length > (p.gist || "").length + 20
      ? h("details", {}, h("summary", {}, "full abstract"), h("p", {}, p.abstract)) : null,
    h("div", { class: "actions" },
      pdf ? h("a", { class: "btn", href: pdf, target: "_blank", rel: "noopener" }, "pdf")
          : h("a", { class: "btn", href: scholar(p.title), target: "_blank", rel: "noopener" }, "find a copy"),
      safeUrl(p.code) ? h("a", { class: "btn", href: p.code, target: "_blank", rel: "noopener" }, "code") : null,
      h("button", { class: "btn", "aria-pressed": isSaved, onclick: () => toggle("saved", p) }, isSaved ? "saved" : "save"),
      h("button", { class: "btn", "aria-pressed": isRead, onclick: () => toggle("read", p) }, isRead ? "read ✓" : "mark read")));
  return el;
}

function toggle(which, p) {
  const s = state[which];
  s.has(p.id) ? s.delete(p.id) : s.add(p.id);
  persist(); render();
}

function section(f, kind, papers, label, sub, initial) {
  const key = f.id + ":" + kind;
  const showAll = state.open[key];
  const shown = showAll ? papers : papers.slice(0, initial);
  const wrap = h("div", {},
    h("h2", {}, f.name, " ", h("span", { class: "count" }, `${shown.length}/${papers.length}`)),
    label ? h("div", { class: "label" }, label) : null,
    sub ? h("p", { class: "sub" }, sub) : h("p", { class: "sub" }, f.blurb));
  if (!papers.length) {
    wrap.append(h("div", { class: "empty" }, "Nothing here. The source had no data for this on the last refresh."));
    return wrap;
  }
  shown.forEach(p => wrap.append(card(p, { mode: kind })));
  if (papers.length > initial) {
    wrap.append(h("div", { class: "more" }, h("button", { class: "btn", onclick: () => { state.open[key] = !showAll; render(); } },
      showAll ? "show fewer" : `show ${papers.length - initial} more`)));
  } else {
    wrap.append(h("p", { class: "done" }, "That's the list. Go read one."));
  }
  return wrap;
}

function viewToday(root) {
  const fs = state.data.fields.filter(f => state.fields.has(f.id));
  if (!fs.length) return root.append(h("div", { class: "empty" }, "Pick a field above. Two or three is plenty."));
  for (const f of fs) {
    if (f.trending.length >= 3)
      root.append(section(f, "trending", f.trending, "trending on Hugging Face, ranked by upvotes", null, 3));
    else
      root.append(section(f, "fresh", f.fresh, "newest on arXiv, not ranked (no reliable trending signal here)", null, 3));
  }
}

function viewClassics(root) {
  const fs = state.data.fields.filter(f => state.fields.has(f.id));
  root.append(h("div", { class: "seg", role: "group", "aria-label": "Range" },
    ...[["all", "all-time"], ["rising", "last 12 months"]].map(([k, t]) =>
      h("button", { "aria-pressed": state.range === k, onclick: () => { state.range = k; persist(); render(); } }, t))));
  if (!fs.length) return root.append(h("div", { class: "empty" }, "Pick a field above."));
  for (const f of fs) {
    const rising = state.range === "rising";
    root.append(section(f, rising ? "rising" : "classic", rising ? f.rising : f.classics,
      rising ? "most cited since last year, top venues" : "most cited at the top venues, all time",
      "Citations measure influence, not quality. Treat it as a reading order, not a verdict.", 5));
  }
}

function viewPaths(root) {
  root.append(h("p", { class: "hint" }, "Hand-picked, in reading order. Do one path, not all of them."));
  for (const p of state.data.paths) {
    const done = p.items.filter(i => state.read.has(i.id)).length;
    root.append(h("div", { class: "path" },
      h("h2", {}, p.title, " ", h("span", { class: "count" }, `${done}/${p.items.length} read`)),
      h("p", { class: "sub" }, p.blurb),
      h("ol", {}, ...p.items.map(i => card(i, { why: i.why, level: i.level, tag: "li" })))));
  }
}

function allPapers() {
  const m = new Map();
  for (const f of state.data.fields) for (const k of ["trending", "fresh", "classics", "rising"])
    for (const p of f[k]) if (!m.has(p.id)) m.set(p.id, p);
  for (const pa of state.data.paths) for (const p of pa.items) m.set(p.id, p);
  return m;
}

function viewSaved(root) {
  const all = allPapers();
  const list = [...state.saved].map(id => all.get(id)).filter(Boolean);
  if (!list.length) return root.append(h("div", { class: "empty" }, "Nothing saved. Hit “save” on a paper you want to come back to."));
  root.append(h("h2", {}, "Saved ", h("span", { class: "count" }, String(list.length))));
  list.forEach(p => root.append(card(p, {})));
  root.append(h("p", { class: "hint" }, "Saved items older than the current data refresh may not show up here."));
}

function renderChrome() {
  const tabs = document.getElementById("tabs");
  tabs.replaceChildren(...TABS.map(([k, t]) =>
    h("button", { "aria-current": state.tab === k, onclick: () => { state.tab = k; persist(); render(); } }, t)));
  const bar = document.getElementById("fieldbar");
  bar.hidden = state.tab === "paths" || state.tab === "saved";
  bar.replaceChildren(...state.data.fields.map(f =>
    h("button", { class: "chip", "aria-pressed": state.fields.has(f.id), title: f.blurb,
      onclick: () => { state.fields.has(f.id) ? state.fields.delete(f.id) : state.fields.add(f.id); persist(); render(); } }, f.name)));
}

function render() {
  renderChrome();
  const root = document.getElementById("view");
  root.replaceChildren();
  ({ today: viewToday, classics: viewClassics, paths: viewPaths, saved: viewSaved }[state.tab] || viewToday)(root);
}

// Dark by default; light is opt-in and remembered. index.html applies it before first paint.
function setupTheme() {
  const btn = document.getElementById("theme");
  const paint = () => {
    const light = document.documentElement.dataset.theme === "light";
    btn.textContent = light ? "☾ dark" : "☀ light";
    btn.setAttribute("aria-label", light ? "Switch to dark mode" : "Switch to light mode");
  };
  btn.addEventListener("click", () => {
    const light = document.documentElement.dataset.theme !== "light";
    if (light) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    LS.set("theme", light ? "light" : "dark");
    paint();
  });
  paint();
}
setupTheme();

// "2026-12-12 19:44 UTC" -> "updated today · 19:44 UTC". Warns if the daily build looks stuck.
function showUpdated(stamp) {
  const el = document.getElementById("updated");
  const t = new Date(stamp.replace(" UTC", "Z").replace(" ", "T"));
  if (isNaN(t)) { el.textContent = "updated " + stamp; return; }
  const hours = (Date.now() - t.getTime()) / 36e5;
  const sameDay = new Date().toDateString() === t.toDateString();
  const when = sameDay ? "today" : hours < 48 ? "yesterday" : Math.floor(hours / 24) + " days ago";
  el.textContent = `updated ${when} · ${stamp.slice(11)}`;
  el.title = "Time of the last data build, refreshed daily at 05:30 UTC";
  if (hours > 48) { el.classList.add("stale"); el.textContent += " · the daily refresh may be stuck"; }
}

fetch("data/papers.json").then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(d => {
  state.data = d;
  document.getElementById("gen").textContent = d.generated;
  showUpdated(d.generated);
  if (d.problems && d.problems.length)
    document.getElementById("problems").textContent = `${d.problems.length} source(s) failed on the last refresh, so some lists may be short.`;
  render();
}).catch(e => {
  document.getElementById("view").replaceChildren(h("div", { class: "empty" },
    "Couldn't load data/papers.json (" + e.message + "). Run scripts/build_data.py first, and serve the site over http, not file://."));
});
