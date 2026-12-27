"use strict";
/* Jarvis HUD. Plain JavaScript, no libraries.
   Safety rule: text from Jarvis, tools, emails or web pages is only ever put on screen as plain text
   (never parsed as HTML), so it can never run as code. */

const $ = (id) => document.getElementById(id);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

/* ---------- token and connection ---------- */
let token = "";
try {
  const fromHash = new URLSearchParams(location.hash.slice(1)).get("token");
  if (fromHash) sessionStorage.setItem("jarvis_token", fromHash);
  token = sessionStorage.getItem("jarvis_token") || "";
} catch (e) { /* storage blocked: the token in the address still works for this load */
  token = new URLSearchParams(location.hash.slice(1)).get("token") || "";
}
if (location.hash) history.replaceState(null, "", location.pathname);

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const app = { state: "offline", ready: false, voiceAvailable: false, voiceProblem: "", socket: null, retry: 1000, stopRetrying: false, types: [] };
const orb = { level: 0, target: 0, envelope: null, envelopeStart: 0 };
const pendingFeed = new Map();

function send(message) {
  if (app.socket && app.socket.readyState === WebSocket.OPEN) app.socket.send(JSON.stringify(message));
}

function connect() {
  setConnection("Connecting...", "");
  const socket = new WebSocket(`ws://${location.host}/ws`);
  app.socket = socket;
  socket.onopen = () => socket.send(JSON.stringify({ type: "auth", token }));
  socket.onmessage = (event) => {
    let message;
    try { message = JSON.parse(event.data); } catch (e) { return; }
    handle(message);
  };
  socket.onclose = (event) => {
    app.ready = false;
    setState("offline");
    refreshControls();
    if (event.code === 4401 || event.code === 4403) {
      app.stopRetrying = true;
      setConnection("Not signed in", "bad");
      addInfo("This page does not have the right secret. Close this tab and open the address printed in the Jarvis terminal window (it is new each time Jarvis starts).", "error");
      return;
    }
    setConnection("Disconnected, retrying...", "bad");
    if (!app.stopRetrying) {
      setTimeout(connect, app.retry);
      app.retry = Math.min(app.retry * 1.6, 8000);
    }
  };
}

function setConnection(text, kind) {
  const chip = $("connection");
  chip.textContent = text;
  chip.className = "chip status" + (kind ? " " + kind : "");
}

/* ---------- incoming messages ---------- */
function handle(m) {
  switch (m.type) {
    case "hello": return onHello(m);
    case "boot": setStateLabel(m.failed ? "Could not start" : m.text); if (m.failed) addInfo(m.text, "error"); return;
    case "ready": return send({ type: "hello" });
    case "state": return setState(m.state);
    case "message": return addMessage(m.role, m.text, m.voice, false, m.meta);
    case "usage": return showUsage(m);
    case "note": return addNote(m.text);
    case "info": return addInfo(m.text, m.level);
    case "tool": return onTool(m);
    case "approval": return showApproval(m);
    case "approval_done": return clearApproval(m);
    case "level": orb.target = Math.min(1, Math.sqrt(m.v) * 2.4); return;
    case "envelope": orb.envelope = m.levels; orb.envelopeStep = m.step * 1000; orb.envelopeStart = performance.now(); return;
    case "memory_changed": return loadMemories();
    case "voice": return applyVoice(m);
    case "model": $("model-select").value = m.name; return;
    case "reset": $("log").replaceChildren(); return;
  }
}

function onHello(m) {
  app.retry = 1000;
  app.ready = m.ready;
  app.types = m.types || [];
  setConnection("Connected", "ok");
  $("log").replaceChildren();
  (m.transcript || []).forEach((t) => addMessage(t.role, t.text, t.voice, true, t.meta));
  if (m.ready && !(m.transcript || []).length) addInfo("Jarvis is ready. Type a message below, or press Talk and speak.");
  scrollLog();
  const feed = $("feed");
  feed.replaceChildren();
  pendingFeed.clear();
  (m.feed || []).forEach(onTool);
  $("approvals").replaceChildren();
  (m.approvals || []).forEach(showApproval);
  applyVoice(m.voice || {});
  if (m.ready) {
    const select = $("model-select");
    select.replaceChildren(...(m.models || []).map((name) => new Option(name, name)));
    select.value = m.model;
    select.disabled = false;
    renderServers(m.servers || [], m.tools_total, m.local);
    if (m.usage) showUsage(m.usage);
    fillTypes();
    $("memory-count").textContent = m.memory ? `(${m.memory.count})` : "";
    loadMemories();
    setState(m.state || "idle");
  } else {
    setState("starting");
    setStateLabel(m.boot || "Starting");
  }
  refreshControls();
}

/* ---------- state, label, controls ---------- */
const LABELS = { idle: "Standby", listening: "Listening", thinking: "Thinking", speaking: "Speaking", offline: "Offline", starting: "Starting" };
function setState(state) {
  app.state = state;
  if (state !== "speaking") orb.envelope = null;
  if (state !== "listening" && state !== "speaking") orb.target = 0;
  setStateLabel(LABELS[state] || state, state);
  refreshControls();
}
function setStateLabel(text, state) {
  const label = $("state-label");
  label.textContent = text;
  label.dataset.state = state || app.state;
}
function refreshControls() {
  const idle = app.state === "idle" && app.ready;
  $("send-button").disabled = !idle;
  $("talk-button").disabled = !idle || !app.voiceAvailable;
  $("talk-button").title = app.voiceAvailable ? "Click, then speak and pause" : `Voice unavailable: ${app.voiceProblem || "not ready"}`;
  $("reset-button").disabled = !idle;
  $("stop-button").hidden = !(app.state === "listening" || app.state === "speaking");
}
function applyVoice(v) {
  app.voiceAvailable = !!v.available;
  app.voiceProblem = v.problem || "";
  $("voice-mode-value").textContent = v.mode || "auto";
  refreshControls();
}

/* ---------- chat ---------- */
function scrollLog() { const log = $("log"); log.scrollTop = log.scrollHeight; }

function addMessage(role, text, voice, quiet, meta) {
  const box = el("div", "msg " + role);
  box.appendChild(el("div", "who", role === "user" ? (voice ? "You (voice)" : "You") : "Jarvis"));
  renderText(box, text);
  if (meta) box.appendChild(el("div", "meta", meta));
  $("log").appendChild(box);
  if (!quiet) scrollLog();
}
function addNote(text) { const box = el("div", "msg note", text); $("log").appendChild(box); scrollLog(); }
function addInfo(text, level) { const box = el("div", "msg info " + (level || ""), text); $("log").appendChild(box); scrollLog(); }

/* A tiny, safe formatter: paragraphs, bullet and numbered lists, `code`, **bold**, ``` code blocks. */
function renderText(container, text) {
  const parts = String(text).split(/```/);
  parts.forEach((part, index) => {
    if (index % 2 === 1) {
      const pre = el("pre");
      pre.appendChild(el("code", "", part.replace(/^[\w+-]*\n/, "").replace(/\n$/, "")));
      container.appendChild(pre);
      return;
    }
    const lines = part.split("\n");
    let list = null, paragraph = [];
    const flush = () => { if (paragraph.length) { const p = el("p"); inline(p, paragraph.join("\n")); container.appendChild(p); paragraph = []; } };
    for (const line of lines) {
      const bullet = line.match(/^\s*[-*•]\s+(.*)/), numbered = line.match(/^\s*\d+[.)]\s+(.*)/);
      if (bullet || numbered) {
        flush();
        const wanted = bullet ? "UL" : "OL";
        if (!list || list.tagName !== wanted) { list = el(wanted.toLowerCase()); container.appendChild(list); }
        const item = el("li"); inline(item, (bullet || numbered)[1]); list.appendChild(item);
      } else if (!line.trim()) { flush(); list = null; }
      else { list = null; paragraph.push(line); }
    }
    flush();
  });
}
function inline(parent, text) {
  text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).forEach((chunk) => {
    if (!chunk) return;
    if (chunk.length > 2 && chunk[0] === "`" && chunk.endsWith("`")) parent.appendChild(el("code", "", chunk.slice(1, -1)));
    else if (chunk.startsWith("**") && chunk.endsWith("**") && chunk.length > 4) parent.appendChild(el("strong", "", chunk.slice(2, -2)));
    else parent.appendChild(document.createTextNode(chunk));
  });
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const box = $("input");
  const text = box.value.trim();
  if (!text || $("send-button").disabled) return;
  send({ type: "chat", text });
  box.value = "";
  autosize();
});
$("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("composer").requestSubmit(); }
});
function autosize() { const box = $("input"); box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 140) + "px"; }
$("input").addEventListener("input", autosize);
$("talk-button").addEventListener("click", () => send({ type: "listen" }));
$("stop-button").addEventListener("click", () => send({ type: "stop" }));
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  if (!$("budget-pop").hidden) { $("budget-pop").hidden = true; $("usage-chip").setAttribute("aria-expanded", "false"); return; }
  send({ type: "stop" });
});
$("reset-button").addEventListener("click", () => send({ type: "reset" }));
$("model-select").addEventListener("change", (event) => send({ type: "model", name: event.target.value }));
$("voice-mode").addEventListener("click", () => {
  const order = ["auto", "on", "off"];
  const current = $("voice-mode-value").textContent;
  send({ type: "voice_mode", mode: order[(order.indexOf(current) + 1) % 3] });
});

/* ---------- tools panel ---------- */
function renderServers(servers, total, local) {
  const box = $("servers");
  box.replaceChildren();
  if (local) {
    const row = el("div", "server");
    row.appendChild(el("span", "dot " + (local.ready ? "connected" : "")));
    row.appendChild(el("span", "", `local brain (free)`));
    row.appendChild(el("span", "detail" + (local.ready ? " free" : ""), local.ready ? "ready" : "not running"));
    row.title = local.detail || "";
    box.appendChild(row);
  }
  servers.forEach((s) => {
    const row = el("div", "server");
    row.appendChild(el("span", "dot " + s.status));
    row.appendChild(el("span", "", `${s.name} (${s.tools})`));
    if (s.status === "failed" && s.detail) row.appendChild(el("span", "detail", s.detail));
    box.appendChild(row);
  });
  box.appendChild(el("div", "detail", `${total || 0} tools available in total`));
}

const BADGES = {
  running: ["running", "running"], waiting: ["waiting for you", "waiting"], auto: ["auto", "auto"], approved: ["approved", "approved"],
  denied: ["denied", "denied"], blocked: ["blocked", "blocked"],
};
function onTool(m) {
  const list = $("feed");
  const empty = list.querySelector(".empty");
  if (empty) empty.remove();
  let item = pendingFeed.get(m.id);
  if (!item) {
    item = el("li");
    item.appendChild(el("div", "head"));
    item.firstChild.appendChild(el("span", "name", m.name));
    item.firstChild.appendChild(el("span", "badge running", "running"));
    const details = el("details");
    details.appendChild(el("summary", "", "details"));
    details.appendChild(el("pre"));
    item.appendChild(details);
    list.prepend(item);
    pendingFeed.set(m.id, item);
    while (list.children.length > 30) list.lastChild.remove();
  }
  item.dataset.name = m.name;
  let status = "running";
  if (m.phase === "end") status = m.how || "auto";
  setBadge(item, status);
  const lines = Object.entries(m.args || {}).map(([k, v]) => `${k}: ${v}`);
  if (m.phase === "end") lines.push("", "result: " + (m.result || ""));
  item.querySelector("pre").textContent = lines.join("\n");
}
function setBadge(item, status) {
  const badge = item.querySelector(".badge");
  const [text, cls] = BADGES[status] || [status, "auto"];
  badge.textContent = text;
  badge.className = "badge " + cls;
}

/* ---------- permission questions ---------- */
function showApproval(m) {
  if (document.querySelector(`[data-approval="${CSS.escape(m.id)}"]`)) return;
  // Mark the matching running tool in the activity list as waiting for you.
  for (const item of $("feed").children) {
    if (item.dataset && item.dataset.name === m.tool && item.querySelector(".badge.running")) { setBadge(item, "waiting"); break; }
  }
  const card = el("div", "approval");
  card.dataset.approval = m.id;
  card.setAttribute("role", "alertdialog");
  card.setAttribute("aria-label", "Jarvis asks permission");
  card.appendChild(el("h4", "", "Jarvis wants to run"));
  card.appendChild(el("div", "tool-name", m.tool));
  const list = el("dl");
  Object.entries(m.args || {}).forEach(([k, v]) => { list.appendChild(el("dt", "", k)); list.appendChild(el("dd", "", v)); });
  card.appendChild(list);
  if (m.about) card.appendChild(el("div", "about", m.about));
  const buttons = el("div", "buttons");
  const allow = el("button", "btn allow", "Allow");
  const deny = el("button", "btn danger", "Deny");
  allow.type = deny.type = "button";
  allow.addEventListener("click", () => answer(m.id, true, card));
  deny.addEventListener("click", () => answer(m.id, false, card));
  buttons.append(deny, allow);
  card.appendChild(buttons);
  $("approvals").appendChild(card);
  card.scrollIntoView({ block: "nearest" });
}
function answer(id, allow, card) {
  card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  send({ type: "approval", id, allow });
}
function clearApproval(m) {
  const card = document.querySelector(`[data-approval="${CSS.escape(m.id)}"]`);
  if (card) card.remove();
  if (!m.allowed && m.reason !== "answered") addInfo(`The question was not answered (${m.reason}), so it counted as No.`, "warn");
}

/* ---------- memory panel ---------- */
async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { "X-Jarvis-Token": token, "Content-Type": "application/json" } });
  let body = {};
  try { body = await response.json(); } catch (e) { /* not JSON */ }
  if (!response.ok && !body.error) body.error = `Problem (${response.status})`;
  return { ok: response.ok, body };
}
function fillTypes() {
  const filter = $("memory-filter"), adder = $("memory-type");
  if (filter.options.length <= 1) app.types.forEach((t) => filter.appendChild(new Option(t, t)));
  if (!adder.options.length) app.types.forEach((t) => adder.appendChild(new Option(t, t)));
}
let searchTimer = null;
$("memory-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadMemories, 250); });
$("memory-filter").addEventListener("change", loadMemories);

async function loadMemories() {
  if (!app.ready) return;
  const query = new URLSearchParams({ type: $("memory-filter").value, q: $("memory-search").value });
  const { ok, body } = await api("/api/memories?" + query);
  const list = $("memory-list");
  if (!ok) { $("memory-note").textContent = body.error; return; }
  $("memory-count").textContent = `(${body.total})`;
  const searching = $("memory-search").value.trim() !== "";
  $("memory-note").textContent = body.items.length ? (body.semantic ? "Search matches by meaning." : "Search matches words only.") : searching ? "Nothing matched." : "No memories here yet.";
  list.replaceChildren(...body.items.map(memoryItem));
}
function memoryItem(memory) {
  const li = el("li");
  const meta = el("div", "meta");
  meta.appendChild(el("span", "tag " + memory.type, `${memory.type}  #${memory.id}`));
  const actions = el("div", "actions");
  const edit = el("button", "btn small", "Edit"), del = el("button", "btn small danger", "Delete");
  edit.type = del.type = "button";
  actions.append(edit, del);
  meta.appendChild(actions);
  const text = el("div", "text", memory.content);
  li.append(meta, text);
  edit.addEventListener("click", () => editMemory(li, memory));
  del.addEventListener("click", () => confirmDelete(actions, memory));
  return li;
}
function confirmDelete(actions, memory) {
  actions.replaceChildren();
  actions.appendChild(el("span", "note", "Delete?"));
  const yes = el("button", "btn small danger", "Yes"), no = el("button", "btn small", "No");
  yes.type = no.type = "button";
  yes.addEventListener("click", async () => {
    const { ok, body } = await api(`/api/memories/${memory.id}`, { method: "DELETE" });
    $("memory-note").textContent = ok ? `Deleted memory #${memory.id}.` : body.error;
    loadMemories();
  });
  no.addEventListener("click", loadMemories);
  actions.append(yes, no);
}
function editMemory(li, memory) {
  const box = el("textarea");
  box.value = memory.content;
  box.maxLength = 1000;
  const row = el("div", "actions");
  const save = el("button", "btn small", "Save"), cancel = el("button", "btn small", "Cancel");
  save.type = cancel.type = "button";
  row.append(save, cancel);
  li.querySelector(".text").replaceWith(box);
  li.appendChild(row);
  box.focus();
  save.addEventListener("click", async () => {
    const { ok, body } = await api(`/api/memories/${memory.id}`, { method: "PUT", body: JSON.stringify({ content: box.value }) });
    $("memory-note").textContent = ok ? `Updated memory #${memory.id}.` : body.error;
    if (ok) loadMemories();
  });
  cancel.addEventListener("click", loadMemories);
}
$("memory-add").addEventListener("submit", async (event) => {
  event.preventDefault();
  const content = $("memory-text").value.trim();
  if (!content) return;
  const { ok, body } = await api("/api/memories", { method: "POST", body: JSON.stringify({ type: $("memory-type").value, content }) });
  $("memory-note").textContent = ok ? (body.status === "updated" ? `Already remembered; refreshed #${body.id}.` : `Saved as #${body.id}.`) : body.error;
  if (ok) { $("memory-text").value = ""; loadMemories(); }
});

/* ---------- the orb ---------- */
const canvas = $("orb"), ctx = canvas.getContext("2d");
const COLORS = { idle: [61, 224, 255], starting: [61, 224, 255], offline: [255, 107, 122], listening: [93, 255, 176], thinking: [255, 179, 71], speaking: [150, 240, 255] };
let tone = [61, 224, 255], angle = 0, last = performance.now(), bars = new Array(72).fill(0);

function sizeCanvas() {
  const ratio = window.devicePixelRatio || 1, box = canvas.getBoundingClientRect();
  canvas.width = Math.max(1, Math.round(box.width * ratio));
  canvas.height = Math.max(1, Math.round(box.height * ratio));
}
window.addEventListener("resize", () => { sizeCanvas(); if (reducedMotion) draw(performance.now()); });

function currentLevel(now) {
  if (app.state === "speaking") {
    if (orb.envelope) {
      const index = Math.floor((now - orb.envelopeStart) / orb.envelopeStep);
      return index >= 0 && index < orb.envelope.length ? orb.envelope[index] : 0.08;
    }
    return 0.15;
  }
  if (app.state === "listening") return orb.target;
  if (app.state === "thinking") return 0.25 + 0.15 * Math.sin(now / 260);
  return 0.05 + 0.04 * Math.sin(now / 900);
}

function draw(now) {
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now;
  const goal = COLORS[app.state] || COLORS.idle;
  tone = tone.map((c, i) => c + (goal[i] - c) * 0.08);
  const rgb = tone.map(Math.round).join(",");
  const target = currentLevel(now);
  orb.level += (target - orb.level) * (reducedMotion ? 1 : 0.25);
  const speed = app.state === "thinking" ? 1.6 : app.state === "idle" || app.state === "starting" ? 0.25 : 0.7;
  if (!reducedMotion) angle += dt * speed;

  const w = canvas.width, h = canvas.height, cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2;
  ctx.clearRect(0, 0, w, h);
  ctx.lineCap = "round";

  // outer bars (the "waveform"): each bar eases toward a value made from the level plus a little shape
  const count = bars.length;
  for (let i = 0; i < count; i++) {
    const wobble = reducedMotion ? 0.5 : 0.5 + 0.5 * Math.sin(i * 1.7 + now / 170) * Math.sin(i * 0.6 - now / 330);
    const want = 0.06 + orb.level * (0.35 + 0.65 * wobble);
    bars[i] += (want - bars[i]) * 0.35;
    const a = (i / count) * Math.PI * 2 - Math.PI / 2;
    const inner = R * 0.70, outer = inner + R * 0.2 * Math.min(1, bars[i] * 1.4);
    ctx.strokeStyle = `rgba(${rgb},${0.35 + 0.6 * bars[i]})`;
    ctx.lineWidth = Math.max(1.5, R * 0.017);
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
    ctx.lineTo(cx + Math.cos(a) * outer, cy + Math.sin(a) * outer);
    ctx.stroke();
  }

  // thin outer ring with tick marks (turns slowly)
  ctx.strokeStyle = `rgba(${rgb},0.45)`;
  ctx.lineWidth = Math.max(1, R * 0.006);
  ctx.beginPath(); ctx.arc(cx, cy, R * 0.97, 0, Math.PI * 2); ctx.stroke();
  for (let i = 0; i < 60; i++) {
    const a = angle * 0.5 + (i / 60) * Math.PI * 2, long = i % 5 === 0;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(a) * R * 0.97, cy + Math.sin(a) * R * 0.97);
    ctx.lineTo(cx + Math.cos(a) * R * (long ? 0.91 : 0.94), cy + Math.sin(a) * R * (long ? 0.91 : 0.94));
    ctx.stroke();
  }

  // broken arcs turning the other way (fast while thinking)
  ctx.lineWidth = Math.max(2, R * 0.02);
  for (let i = 0; i < 3; i++) {
    const start = -angle * 1.3 + i * (Math.PI * 2 / 3);
    ctx.strokeStyle = `rgba(${rgb},${app.state === "thinking" ? 0.95 : 0.55})`;
    ctx.beginPath(); ctx.arc(cx, cy, R * 0.63, start, start + 1.15); ctx.stroke();
  }
  ctx.lineWidth = Math.max(1, R * 0.008);
  ctx.setLineDash([R * 0.02, R * 0.035]);
  ctx.strokeStyle = `rgba(${rgb},0.4)`;
  ctx.beginPath(); ctx.arc(cx, cy, R * 0.54, angle, angle + Math.PI * 2); ctx.stroke();
  ctx.setLineDash([]);

  // glowing core, grows a little with the level
  const core = R * (0.34 + 0.09 * orb.level);
  const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, core * 1.9);
  glow.addColorStop(0, `rgba(255,255,255,${0.75 + 0.2 * orb.level})`);
  glow.addColorStop(0.28, `rgba(${rgb},0.9)`);
  glow.addColorStop(0.65, `rgba(${rgb},0.22)`);
  glow.addColorStop(1, `rgba(${rgb},0)`);
  ctx.fillStyle = glow;
  ctx.beginPath(); ctx.arc(cx, cy, core * 1.9, 0, Math.PI * 2); ctx.fill();

  if (!reducedMotion) requestAnimationFrame(draw);
}
sizeCanvas();
if (reducedMotion) { setInterval(() => draw(performance.now()), 400); } else { requestAnimationFrame(draw); }
if (!token) {
  setConnection("No secret", "bad");
  addInfo("Open the address printed in the Jarvis terminal window; it carries the secret this page needs.", "error");
} else {
  connect();
}

/* ---------- usage meter ---------- */
function money(v) { return v < 0.1 ? "$" + v.toFixed(4) : "$" + v.toFixed(2); }
function kilo(n) { return n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(n); }
function showUsage(u) {
  const chip = $("usage-chip");
  $("usage-text").textContent = `${money(u.spent)} / $${u.limit.toFixed(2)}`;
  chip.className = "chip" + (u.level === "ok" ? "" : " " + (u.level === "capped" ? "capped" : "warn"));
  chip.style.setProperty("--fill", Math.min(100, Math.round(u.fraction * 100)) + "%");
  const cached = u.cache_read ? `, ${kilo(u.cache_read)} re-read cheaply from the cache` : "";
  $("usage-detail").textContent = `${u.calls} model calls today. ${kilo(u.tokens_in)} tokens in${cached}, ${kilo(u.tokens_out)} out.` +
    (u.level === "capped" ? " Daily limit reached." : u.level === "warn" ? " Close to the daily limit." : "");
  if (document.activeElement !== $("budget-input")) $("budget-input").value = u.limit;
}
$("usage-chip").addEventListener("click", () => {
  const pop = $("budget-pop");
  pop.hidden = !pop.hidden;
  $("usage-chip").setAttribute("aria-expanded", String(!pop.hidden));
  if (!pop.hidden) $("budget-input").focus();
});
$("budget-pop").addEventListener("submit", (event) => {
  event.preventDefault();
  const value = parseFloat($("budget-input").value);
  if (Number.isFinite(value) && value >= 0) send({ type: "budget", limit: value });
  $("budget-pop").hidden = true;
  $("usage-chip").setAttribute("aria-expanded", "false");
});
