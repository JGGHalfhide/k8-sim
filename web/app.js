// K8s Ticket Lab dashboard. Polls /api/state; all game logic lives in the backend.
"use strict";

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let state = null;
let selected = Number(localStorage.getItem("ktl.selected")) || null;
let detailSig = "";
let answerDraft = {};
let busy = {};            // ticket_id -> action label while a request is in flight
let lastCheck = {};       // ticket_id -> last resolve response
let stateFetchedAt = 0;

// ---------------------------------------------------------------- markdown (tiny, safe subset)
function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
}
function md(src) {
  const lines = String(src || "").replace(/\r/g, "").split("\n");
  let out = "", para = [], list = null, code = null;
  const flushPara = () => { if (para.length) { out += `<p>${inline(para.join(" "))}</p>`; para = []; } };
  const flushList = () => { if (list) { out += `<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`; list = null; } };
  for (const line of lines) {
    if (code !== null) {
      if (/^```/.test(line)) { out += `<pre><code>${esc(code.join("\n"))}</code></pre>`; code = null; }
      else code.push(line);
      continue;
    }
    if (/^```/.test(line)) { flushPara(); flushList(); code = []; continue; }
    const ul = line.match(/^\s*[-*]\s+(.*)/), ol = line.match(/^\s*\d+[.)]\s+(.*)/);
    if (ul || ol) {
      flushPara();
      const tag = ul ? "ul" : "ol";
      if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
      list.items.push((ul || ol)[1]);
      continue;
    }
    if (!line.trim()) { flushPara(); flushList(); continue; }
    if (list && /^\s{2,}/.test(line)) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
    flushList();
    para.push(line.trim());
  }
  if (code !== null) out += `<pre><code>${esc(code.join("\n"))}</code></pre>`;
  flushPara(); flushList();
  return out;
}

// ---------------------------------------------------------------- api
async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error((data && data.error) || data.detail || res.statusText);
  return data;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), bad ? 6000 : 3000);
}

async function refresh() {
  try {
    state = await api("/api/state");
    stateFetchedAt = Date.now();
    render();
  } catch (e) {
    $("#shift-stats").innerHTML = `<span class="error">Backend unreachable: ${esc(e.message)}</span>`;
  }
}

async function act(t, action, body) {
  const id = t.ticket_id;
  busy[id] = action;
  render(true);
  try {
    const res = await api(`/api/tickets/${id}/${action}`, { method: "POST", body: body || {} });
    if (action === "resolve") {
      lastCheck[id] = res;
      if (res.passed) toast(`Resolved: +${res.score.points} points`);
      else toast(res.revealed_hint ? "Some checks failed. A hint was revealed." : "Some checks failed.", true);
    }
    if (action === "hint") toast(`Hint ${res.tier} revealed`);
  } catch (e) {
    toast(e.message, true);
  } finally {
    delete busy[id];
    await refresh();
  }
}

// ---------------------------------------------------------------- formatting
const fmtTime = (s) => {
  s = Math.max(0, Math.floor(s));
  const m = Math.floor(s / 60), r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
};
const dots = (n) => `<span class="dots" title="difficulty ${n}">${"●".repeat(n)}<span class="off">${"●".repeat(3 - n)}</span></span>`;
const stateLabel = { open: "Open", deploying: "Deploying", in_progress: "In progress", resolved: "Resolved", forfeited: "Forfeited" };
const elapsed = (t) => (t.elapsed_seconds ?? 0) + (["in_progress", "deploying"].includes(t.state) && t.elapsed_seconds != null ? (Date.now() - stateFetchedAt) / 1000 : 0);

// ---------------------------------------------------------------- render
function render(force = false) {
  renderTop();
  renderQueue();
  renderDetail(force);
}

function renderTop() {
  const s = state && state.shift;
  if (!s) { $("#shift-stats").innerHTML = ""; return; }
  const quick = s.mode === "quick";
  const stat = (v, l) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`;
  $("#shift-stats").innerHTML =
    (quick ? stat("Quick", "Ticket") : stat(`#${s.id}`, "Shift")) +
    (s.topic !== "any" ? `<div class="stat topic-stat"><b title="${esc(s.topic_label)}">${esc(s.topic_label)}</b><span>Topic</span></div>` : "") +
    stat(s.score, "Points") +
    (quick ? "" : stat(`${s.resolved}/${s.total}`, "Resolved") + stat(s.forfeited, "Forfeited"));
}

function renderQueue() {
  const list = $("#tickets");
  const tickets = (state && state.tickets) || [];
  $("#empty-queue").hidden = tickets.length > 0;
  $("#pool-size").textContent = state ? `${state.pool_size} validated scenarios in the pool.` : "";
  const active = tickets.filter((t) => ["deploying", "in_progress"].includes(t.state)).length;
  $("#active-count").textContent = tickets.length ? `${active}/${state.max_active} active` : "";
  if (tickets.length && !tickets.some((t) => t.ticket_id === selected)) selected = tickets[0].ticket_id;
  list.innerHTML = tickets.map((t) => `
    <li class="ticket sev-${esc(t.severity)} ${t.ticket_id === selected ? "selected" : ""} ${["resolved", "forfeited"].includes(t.state) ? "closed" : ""}"
        data-id="${t.ticket_id}" tabindex="0">
      <div class="row">
        <span class="pill sev">${esc(t.severity)}</span>
        <span class="title">${esc(t.title)}</span>
        <span class="pill state-${t.state}">${t.state === "resolved" ? "+" + t.points : stateLabel[t.state]}</span>
      </div>
      <div class="meta">
        <span class="mono">${esc(t.scenario_id)}</span><span>${esc(t.type)}</span>${dots(t.difficulty || 1)}
        <span>par ${fmtTime(t.par_seconds || 0)}</span><span>${t.worth ?? "?"} pts</span>
      </div>
    </li>`).join("");
}

function sigOf(t) {
  const { elapsed_seconds, ...rest } = t;
  return JSON.stringify([rest, busy[t.ticket_id] || null, lastCheck[t.ticket_id] || null]);
}

function renderDetail(force) {
  const t = state && state.tickets && state.tickets.find((x) => x.ticket_id === selected);
  const el = $("#detail");
  if (!t) { el.innerHTML = `<div class="empty"><p>${state && state.shift ? "Select a ticket." : ""}</p></div>`; detailSig = ""; return; }
  const sig = sigOf(t);
  if (!force && sig === detailSig) { tickTimer(t); return; }
  detailSig = sig;

  const b = busy[t.ticket_id];
  const st = t.state;
  const isOpen = st === "open", inProg = st === "in_progress", deploying = st === "deploying";
  const closed = st === "resolved" || st === "forfeited";
  const hintsLeft = (t.hint_count || 0) - (t.hints_revealed || 0);
  const kcCmd = `eval "$(ktl env ${t.scenario_id})"`;

  let html = `
    <div class="d-head">
      <div>
        <div class="d-meta">
          <span class="pill sev sev-${esc(t.severity)}">${esc(t.severity)}</span>
          <span class="pill state-${st}">${stateLabel[st]}</span>
          <span class="mono">${esc(t.scenario_id)}</span><span class="sep">·</span>
          <span>${esc(t.type)}</span><span class="sep">·</span>${dots(t.difficulty || 1)}<span class="sep">·</span>
          <span>${t.worth} pts</span><span class="sep">·</span>
          <span>${(t.domains || []).map(esc).join(", ")}</span>
        </div>
        <h1>${esc(t.title)}</h1>
      </div>
      <div class="timer" id="timer"></div>
    </div>
    <div class="card desc">${md(t.description)}</div>`;

  if (deploying) {
    html += `<div class="card"><div class="progress"><span class="spinner"></span><span>Setting up namespace <code>${esc(t.namespace)}</code>: ${esc(t.progress || "")}</span></div></div>`;
  }
  if (t.last_error && isOpen) {
    html += `<div class="card"><h3>Setup failed</h3><p class="error">${esc(t.last_error)}</p><p class="muted">The namespace was torn down; you can Start again.</p></div>`;
  }

  const kept = closed && t.resources === "kept";
  if (closed && t.resources === "tearing_down") {
    html += `<div class="card"><div class="progress"><span class="spinner"></span><span>Tearing down namespace <code>${esc(t.namespace)}</code>…</span></div></div>`;
  }
  if (inProg || kept) {
    html += `
      <div class="card">
        <h3>${kept ? "Resources still up" : "Your access"}</h3>
        ${kept ? `<p class="muted">The ticket is closed but its namespace and your access stay until you tear them down,
          start a new queue, or start a ticket that needs the slot. Explore freely: nothing you do now is scored.</p>` : ""}
        <p class="muted">Namespace <code>${esc(t.namespace)}</code>. Point kubectl at the ticket kubeconfig:</p>
        <div class="kc-row"><pre><code>${esc(kcCmd)}</code></pre>
          <button class="btn small" data-copy="${esc(kcCmd)}">Copy</button>
          <a class="btn small" href="/api/tickets/${t.ticket_id}/kubeconfig" download="${esc(t.scenario_id)}.kubeconfig">Download</a>
        </div>
        ${t.workdir ? `<p class="muted">Ticket files (charts, manifests) are in your working directory:</p>
        <div class="kc-row"><pre><code>cd ${esc(t.workdir)}</code></pre>
          <button class="btn small" data-copy="cd ${esc(t.workdir)}">Copy</button></div>` : ""}
        ${(t.requires || []).length ? `<p class="muted">Tools: kubectl, ${t.requires.map((r) => `<code>${esc(r)}</code>`).join(", ")}</p>` : ""}
        ${kept ? `<div class="actions"><span class="spacer"></span>
          <button class="btn danger" data-act="teardown" ${b ? "disabled" : ""}>${b === "teardown" ? "Tearing down…" : "Tear down resources"}</button></div>` : ""}
      </div>`;
  }

  // actions
  if (!closed) {
    html += `<div class="actions">`;
    if (isOpen) html += `<button class="btn primary" data-act="start" ${b ? "disabled" : ""}>Start</button>`;
    if (inProg && t.type !== "investigate") html += `<button class="btn ok" data-act="resolve" ${b ? "disabled" : ""}>${b === "resolve" ? "Checking…" : "Resolved"}</button>`;
    if (inProg || deploying) html += `<button class="btn" data-act="hint" ${b || !hintsLeft ? "disabled" : ""} title="Each hint costs 15% of the ticket's points. Hint 2 also unlocks reference docs.">Hint (${hintsLeft} left)</button>`;
    if (inProg) html += `<button class="btn" data-act="reset" ${b ? "disabled" : ""} title="Tear down and redeploy. The timer and hints carry over.">Reset</button>`;
    html += `<span class="spacer"></span>`;
    if (isOpen || inProg) html += `<button class="btn danger" data-act="quit" ${b ? "disabled" : ""}>Quit</button>`;
    html += `</div>`;
    if (inProg && t.type === "investigate") {
      html += `<div class="answer">
        <input id="answer" placeholder="${esc(t.answer_prompt || "Answer")}" value="${esc(answerDraft[t.ticket_id] || "")}" autocomplete="off" spellcheck="false">
        <button class="btn ok" data-act="resolve" ${b ? "disabled" : ""}>${b === "resolve" ? "Checking…" : "Submit"}</button>
      </div>`;
    }
  }

  // score
  if (st === "resolved" && t.score) {
    const s = t.score;
    html += `<div class="card"><h3>Score</h3><div class="score">
      <div class="big">+${s.points}</div>
      <dl>
        <dt>Ticket points</dt><dd>${s.ticket_points}</dd>
        <dt>Par bonus</dt><dd>${s.under_par ? "+" + s.par_bonus : "missed"}</dd>
        <dt>Hint penalty</dt><dd>${s.hint_penalty ? "−" + s.hint_penalty : "0"}</dd>
        ${s.floor_applied ? "<dt>Floor</dt><dd>applied</dd>" : ""}
      </dl></div></div>`;
  }

  // checks
  const results = (lastCheck[t.ticket_id] && lastCheck[t.ticket_id].results) || t.last_results;
  if (results && results.length) {
    html += `<div class="card"><h3>Last check run</h3><ul class="checks">${results.map((r) => `
      <li class="${r.passed ? "pass" : "fail"}"><span class="mark">${r.passed ? "✓" : "✗"}</span>
      <span>${esc(r.name)}</span>${r.kind === "guard" ? '<span class="kind">guard</span>' : ""}</li>`).join("")}</ul></div>`;
  }

  // hints
  if (t.hints && t.hints.length) {
    html += `<div class="card"><h3>Hints</h3>${t.hints.map((h, i) => `
      <div class="hint"><div class="tier">Hint ${i + 1}</div>${md(h)}</div>`).join("")}</div>`;
  }

  // reference docs: unlocked by the tier-2 hint, always shown once the ticket is closed
  if (t.docs && t.docs.length) {
    html += `<div class="card"><h3>Docs</h3><ul class="docs">${t.docs.map((d) => `
      <li><a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.title)}</a><span class="host">${esc(new URL(d.url).host)}</span></li>`).join("")}</ul></div>`;
  }

  // solution
  if (st === "forfeited" && t.solution) {
    const s = t.solution;
    html += `<div class="card sol"><h3>Solution</h3>${md(s.explanation)}`;
    if (s.commands && s.commands.length) html += `<pre><code>${esc(s.commands.join("\n"))}</code></pre>`;
    if (s.apply_content) html += `<p class="muted">${esc(s.apply)}</p><pre><code>${esc(s.apply_content)}</code></pre>`;
    html += `</div>`;
  }

  el.innerHTML = html;
  tickTimer(t);
  const input = $("#answer");
  if (input) {
    input.addEventListener("input", () => (answerDraft[t.ticket_id] = input.value));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") act(t, "resolve", { answer: input.value }); });
  }
}

function tickTimer(t) {
  const el = $("#timer");
  if (!el || !t) return;
  if (t.elapsed_seconds == null) { el.innerHTML = `<b>${fmtTime(t.par_seconds)}</b><span>par</span>`; el.className = "timer"; return; }
  const e = elapsed(t);
  el.className = "timer" + (e > t.par_seconds ? " over" : "");
  el.innerHTML = `<b>${fmtTime(e)}</b><span>par ${fmtTime(t.par_seconds)}</span>`;
}

// ---------------------------------------------------------------- events
$("#tickets").addEventListener("click", (e) => {
  const li = e.target.closest(".ticket");
  if (!li) return;
  selected = Number(li.dataset.id);
  localStorage.setItem("ktl.selected", selected);
  render(true);
});
$("#tickets").addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.click(); });

$("#detail").addEventListener("click", async (e) => {
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    try { await navigator.clipboard.writeText(copy.dataset.copy); toast("Copied"); } catch { toast("Copy failed", true); }
    return;
  }
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const t = state.tickets.find((x) => x.ticket_id === selected);
  const a = btn.dataset.act;
  if (a === "quit" && !confirm("Quit this ticket? It scores 0 points and the solution is revealed.")) return;
  if (a === "hint" && !confirm("Reveal the next hint? It costs 15% of this ticket's points.")) return;
  if (a === "teardown" && !confirm(`Delete namespace ${t.namespace} and your access to it?`)) return;
  if (a === "reset" && !confirm("Tear down and redeploy this ticket? The timer keeps running.")) return;
  const body = a === "resolve" && t.type === "investigate" ? { answer: ($("#answer") || {}).value || "" } : undefined;
  act(t, a, body);
});

// ---------------------------------------------------------------- new queue dialog
const pref = {
  get mode() { return localStorage.getItem("ktl.newMode") || "shift"; },
  get topic() { return localStorage.getItem("ktl.newTopic") || "any"; },
  get size() { return Number(localStorage.getItem("ktl.newSize")) || (state && state.queue.default_size) || 7; },
};
let topicList = [];

function renderTopics() {
  const mode = $("#newq-form").elements.mode.value;
  const least = state ? state.queue.min_topic_shift : 3;
  const cur = ($("#newq-form").elements.topic || {}).value || pref.topic;
  const item = (o, cls = "") => {
    const off = mode === "shift" && o.key !== "any" && o.count < least;
    return `<label class="topic ${cls} ${off ? "off" : ""}" title="${off ? `Only ${o.count}: too few for a shift` : ""}">
      <input type="radio" name="topic" value="${esc(o.key)}" ${off ? "disabled" : ""} ${o.key === cur && !off ? "checked" : ""}>
      <span>${esc(o.label)}</span><span class="n">${o.count}</span></label>`;
  };
  const groups = {};
  for (const o of topicList.filter((o) => o.group)) (groups[o.group] = groups[o.group] || []).push(o);
  const any = topicList.find((o) => o.key === "any");
  $("#topics").innerHTML =
    `<div class="topic-group any"><h4>Any</h4>${any ? item({ ...any, label: "Random: any topic" }, "exam") : ""}</div>` +
    Object.entries(groups).map(([g, os]) => `<div class="topic-group"><h4>${esc(g)}</h4>${os.map((o) => item(o, o.key.includes(":") ? "" : "exam")).join("")}</div>`).join("");
  if (!$("#newq-form").querySelector("input[name=topic]:checked")) $("#newq-form").querySelector("input[name=topic][value=any]").checked = true;
  syncNewq();
}

function syncNewq() {
  const f = $("#newq-form").elements;
  const mode = f.mode.value, topic = (f.topic && f.topic.value) || "any";
  const o = topicList.find((x) => x.key === topic);
  $(".size-row").hidden = mode !== "shift";
  let note = "";
  if (mode === "shift" && o && topic !== "any" && o.count < Number(f["shift-size"].value))
    note = `${o.label} has ${o.count} tickets: the shift will have ${o.count}.`;
  else if (topic !== "any") note = "Narrowed shifts skip the mixed-type rule.";
  $("#newq-note").textContent = mode === "quick" ? "" : note;
}

async function openNew() {
  const f = $("#newq-form").elements;
  const sel = $("#shift-size");
  if (!sel.options.length && state) {
    const q = state.queue;
    for (let n = q.min_size; n <= q.max_size; n++) sel.add(new Option(n, n));
  }
  sel.value = String(pref.size);
  f.mode.value = pref.mode;
  $("#newq").showModal();
  try { topicList = await api("/api/topics"); } catch (e) { toast(e.message, true); }
  renderTopics();
}

$("#new-open").addEventListener("click", openNew);
document.addEventListener("click", (e) => { if (e.target.closest("[data-new]")) openNew(); });
$("#newq-form").addEventListener("change", (e) => { if (e.target.name === "mode") renderTopics(); else syncNewq(); });
$("#newq").addEventListener("click", (e) => { if (e.target.id === "newq") e.target.close(); });
$("#newq").addEventListener("close", async () => {
  if ($("#newq").returnValue !== "start") return;
  const f = $("#newq-form").elements;
  const body = { mode: f.mode.value, topic: f.topic.value || "any", size: Number(f["shift-size"].value) };
  localStorage.setItem("ktl.newMode", body.mode);
  localStorage.setItem("ktl.newTopic", body.topic);
  localStorage.setItem("ktl.newSize", body.size);
  if (state && state.shift && state.tickets.some((t) => !["resolved", "forfeited"].includes(t.state))
      && !confirm("Replace the current queue? Its unfinished tickets are abandoned.")) return;
  try {
    await api("/api/shifts", { method: "POST", body });
    lastCheck = {};
    await refresh();
    selected = state.tickets.length ? state.tickets[0].ticket_id : null;
    localStorage.setItem("ktl.selected", selected);
    render(true);
  } catch (e) { toast(e.message, true); }
});

refresh();
setInterval(refresh, 2000);
setInterval(() => { if (state) tickTimer(state.tickets.find((x) => x.ticket_id === selected)); }, 1000);

// ---------------------------------------------------------------- theme toggle (dark default)
(() => {
  const btn = document.getElementById("theme");
  const sync = () => { btn.textContent = document.documentElement.dataset.theme === "light" ? "☾" : "☀"; };
  btn.addEventListener("click", () => {
    const light = document.documentElement.dataset.theme !== "light";
    if (light) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    localStorage.setItem("ktl.theme", light ? "light" : "dark");
    sync();
  });
  sync();
})();

// ---------------------------------------------------------------- stats dialog
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
function bar(a, b) {
  const v = pct(a, b);  // can pass 100% with par bonuses; only the bar is capped
  return `<span class="bar ${v < 40 ? "low" : v < 70 ? "mid" : ""}"><i style="width:${Math.min(100, v)}%"></i></span>${b ? v + "%" : "–"}`;
}
function statTable(title, label, rows) {
  if (!rows.length) return "";
  return `<div class="card"><h3>${esc(title)}</h3><table class="tbl">
    <tr><th>${esc(label)}</th><th class="num">Played</th><th class="num">Resolved</th><th>Points earned</th><th class="num">Hints</th></tr>
    ${rows.map((r) => `<tr><td>${esc(r.key)}</td><td class="num">${r.played}</td><td class="num">${r.resolved}</td>
      <td>${bar(r.points, r.possible)} <span class="muted">${r.points}/${r.possible}</span></td><td class="num">${r.hints}</td></tr>`).join("")}
  </table></div>`;
}
const MODE_TABS = [["all", "All"], ["shift", "Shifts"], ["quick", "Quick tickets"]];
let statsMode = localStorage.getItem("ktl.statsMode") || "all";

function recentTable(s, date) {
  if (!s.shifts.length) return "";
  if (s.mode === "quick") {
    const res = { resolved: "Resolved", forfeited: "Quit" };
    return `<div class="card wide"><h3>Recent quick tickets</h3><table class="tbl">
      <tr><th>When</th><th>Ticket</th><th>Topic</th><th>Result</th><th class="num">Time</th><th class="num">Points</th></tr>
      ${s.shifts.map((h) => `<tr><td>${esc(date(h.created_at))}</td>
        <td><span class="mono">${esc(h.scenario_id)}</span> ${esc(h.title)}</td><td>${esc(h.topic_label)}</td>
        <td>${esc(res[h.state] || "Unfinished")}</td>
        <td class="num">${h.seconds != null ? `${fmtTime(h.seconds)}<span class="muted"> / ${fmtTime(h.par_seconds)}</span>` : "–"}</td>
        <td class="num"><b>${h.score}</b></td></tr>`).join("")}
    </table></div>`;
  }
  return `<div class="card"><h3>${s.mode === "all" ? "Recent queues" : "Recent shifts"}</h3><table class="tbl">
    <tr><th>#</th>${s.mode === "all" ? "<th>Mode</th>" : ""}<th>Topic</th><th>Started</th><th class="num">Tickets</th><th class="num">Resolved</th><th class="num">Quit</th><th class="num">Score</th></tr>
    ${s.shifts.map((h) => `<tr><td>${h.id}</td>${s.mode === "all" ? `<td>${h.mode === "quick" ? "Quick" : "Shift"}</td>` : ""}
      <td>${esc(h.topic_label)}</td><td>${esc(date(h.created_at))}</td><td class="num">${h.total}</td>
      <td class="num">${h.resolved || 0}</td><td class="num">${h.forfeited || 0}</td><td class="num"><b>${h.score}</b></td></tr>`).join("")}
  </table></div>`;
}

function renderStats(s) {
  const tabs = `<div class="tabs">${MODE_TABS.map(([k, l]) => `<button class="btn ${k === s.mode ? "on" : ""}" data-stats-mode="${k}">${l}</button>`).join("")}</div>`;
  const t = s.total;
  if (!t.played) {
    return tabs + `<div class="empty"><p>No finished ${s.mode === "quick" ? "quick tickets" : s.mode === "shift" ? "shift tickets" : "tickets"} yet.</p><p class="muted">Resolve or quit a ticket and it shows up here.</p></div>`;
  }
  const count = { all: "Queues", shift: "Shifts", quick: "Quick tickets" }[s.mode];
  const tiles = [
    [s.shift_count, count], [t.points, "Points"], [`${t.resolved}/${t.played}`, "Resolved"],
    [`${pct(t.points, t.possible)}%`, "Of possible points"], [`${pct(t.under_par, t.resolved)}%`, "Under par"],
    [s.time_vs_par != null ? `${s.time_vs_par}%` : "–", "Median time vs par"],
    [(t.hints / t.played).toFixed(1), "Hints per ticket"],
    [`${s.streak.current} · ${s.streak.best}`, "Streak · best"],
  ];
  if (s.mode === "all") tiles.push([`${s.coverage.seen}/${s.coverage.pool}`, "Scenarios seen"]);
  const date = (ts) => new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  return tabs + `
    <div class="tiles">${tiles.map(([v, l]) => `<div class="tile"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("")}</div>
    <div class="stats-grid">
      ${statTable("By type", "Type", s.by_type)}
      ${statTable("By curriculum domain", "Domain", s.by_domain)}
    </div>
    <div class="stats-grid">
      ${recentTable(s, date)}
      ${s.struggled.length ? `<div class="card"><h3>Worth replaying</h3><table class="tbl">
        <tr><th>Scenario</th><th class="num">Played</th><th class="num">Quit</th><th class="num">Hints</th></tr>
        ${s.struggled.map((r) => `<tr><td><span class="mono">${esc(r.key)}</span> ${esc(r.title)}</td><td class="num">${r.played}</td>
          <td class="num">${r.forfeited}</td><td class="num">${r.hints}</td></tr>`).join("")}
      </table></div>` : ""}
    </div>`;
}
async function loadStats() {
  try { $("#stats-body").innerHTML = renderStats(await api(`/api/stats?mode=${statsMode}`)); }
  catch (e) { $("#stats-body").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}
$("#stats-open").addEventListener("click", () => {
  $("#stats-body").innerHTML = `<p class="muted">Loading…</p>`;
  $("#stats").showModal();
  loadStats();
});
$("#stats-body").addEventListener("click", (e) => {
  const b = e.target.closest("[data-stats-mode]");
  if (!b) return;
  statsMode = b.dataset.statsMode;
  localStorage.setItem("ktl.statsMode", statsMode);
  loadStats();
});
$("#stats-close").addEventListener("click", () => $("#stats").close());
$("#stats").addEventListener("click", (e) => { if (e.target.id === "stats") e.target.close(); });
