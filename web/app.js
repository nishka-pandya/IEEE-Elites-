/* Spectator client: one WebSocket to the server, everything else is drawing. */
"use strict";

const S = { header: {}, view: { type: "lobby" }, roster: {}, rosterList: [], phases: [], seq: 0, lastPhase: null };
const RP = { frames: [], idx: 0, playing: false, timer: null, speed: 1, active: false };
const $ = id => document.getElementById(id);
const canvas = $("board"), g = canvas.getContext("2d");
const feedEl = $("feed");
let stick = true;           // auto-scroll the feed unless the user scrolled up

function applyFrame(msg) {
  switch (msg.type) {
    case "event": addEvent(msg.event); break;
    case "view": S.view = msg.view; break;
    case "header": setHeader(msg.header); break;
    case "roster": setRoster(msg.roster); break;
    case "phases": setPhases(msg.phases); break;
  }
}

function updateReplayUI() {
  const sl = $("rp-slider");
  if (!sl) return;
  sl.max = Math.max(0, RP.frames.length - 1);
  sl.value = RP.idx;
  $("rp-pos").textContent = `${RP.frames.length ? RP.idx + 1 : 0} / ${RP.frames.length}`;
  $("rp-play").textContent = RP.playing ? "⏸ Pause" : "▶ Replay";
  $("rp-live").hidden = !RP.active;
}

/* function seekReplay(targetIdx) {
  if (!RP.frames.length) return;
  RP.active = true;
  targetIdx = Math.max(0, Math.min(RP.frames.length - 1, targetIdx));
  feedEl.innerHTML = ""; S.seq = 0; S.lastPhase = null;
  for (let i = 0; i <= targetIdx; i++) applyFrame(RP.frames[i]);
  RP.idx = targetIdx;
  scrollFeed(true);
  updateReplayUI();
} */

function seekReplay(targetIdx) {
  if (!RP.frames.length) return;
  RP.active = true;
  targetIdx = Math.max(0, Math.min(RP.frames.length - 1, targetIdx));
  let v = null, h = null, r = null, p = null;
  const evs = [];
  for (let i = 0; i <= targetIdx; i++) {
    const f = RP.frames[i];
    if (f.type === "view") v = f.view;
    else if (f.type === "header") h = f.header;
    else if (f.type === "roster") r = f.roster;
    else if (f.type === "phases") p = f.phases;
    else if (f.type === "event") evs.push(f.event);
  }
  if (r) setRoster(r);
  if (p) setPhases(p);
  if (h) setHeader(h);
  if (v) S.view = v;
  feedEl.innerHTML = ""; S.seq = 0; S.lastPhase = null;
  for (const ev of evs.slice(-150)) addEvent(ev);
  RP.idx = targetIdx;
  scrollFeed(true);
  updateReplayUI();
}

function stopReplayTimer() {
  RP.playing = false;
  if (RP.timer) { clearInterval(RP.timer); RP.timer = null; }
  updateReplayUI();
}

function startReplay() {
  if (!RP.frames.length) return;
  if (RP.idx >= RP.frames.length - 1) seekReplay(0);
  RP.active = true;
  RP.playing = true;
  updateReplayUI();
  RP.timer = setInterval(() => {
    if (RP.idx >= RP.frames.length - 1) { stopReplayTimer(); return; }
    RP.idx++;
    applyFrame(RP.frames[RP.idx]);
    scrollFeed(true);
    updateReplayUI();
  }, Math.max(20, 120 / RP.speed));
}

$("rp-play").onclick = () => RP.playing ? stopReplayTimer() : startReplay();
$("rp-prev").onclick = () => {
  stopReplayTimer();
  let i = RP.idx - 1;
  while (i > 0 && RP.frames[i].type === "event") i--;
  seekReplay(i);
};
$("rp-next").onclick = () => {
  stopReplayTimer();
  let i = RP.idx + 1;
  while (i < RP.frames.length - 1 && RP.frames[i].type === "event") i++;
  seekReplay(i);
};
$("rp-slider").oninput = e => { stopReplayTimer(); seekReplay(Number(e.target.value)); };
$("rp-speed").onclick = () => {
  RP.speed = RP.speed === 1 ? 2 : RP.speed === 2 ? 4 : 1;
  $("rp-speed").textContent = `${RP.speed}x`;
  if (RP.playing) { stopReplayTimer(); startReplay(); }
};
$("rp-new").onclick = async () => {
  const b = $("rp-new");
  b.disabled = true; b.textContent = "Starting…";
  try {
    const r = await fetch("/api/new", { method: "POST" });
    const j = await r.json();
    if (!r.ok) $("sub").textContent = j.error || "Could not start a new tournament.";
  } catch (err) {
    $("sub").textContent = "Could not reach the server.";
  } finally {
    b.disabled = false; b.textContent = "↻ New tournament";
  }
};
$("rp-live").onclick = () => {
  stopReplayTimer();
  seekReplay(RP.frames.length - 1);
  RP.active = false;
  updateReplayUI();
};

// ------------------------------------------------------------------ websocket
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/watch`);
  ws.onopen = () => setConn(true);
  ws.onclose = () => { setConn(false); setTimeout(connect, 1500); };
  ws.onmessage = m => handle(JSON.parse(m.data));
}
function setConn(on) { const c = $("conn"); c.className = `conn ${on ? "on" : "off"}`; c.textContent = on ? "● live" : "● reconnecting…"; }

function handle(msg) {
  /* switch (msg.type) {
    case "snapshot":
      feedEl.innerHTML = ""; S.seq = 0; S.lastPhase = null;
      setRoster(msg.roster); setHeader(msg.header); setPhases(msg.phases); S.view = msg.view;
      msg.feed.forEach(addEvent); scrollFeed(true); break;
    case "event": addEvent(msg.event); break;
    case "view": S.view = msg.view; break;
    case "header": setHeader(msg.header); break;
    case "roster": setRoster(msg.roster); break;
    case "phases": setPhases(msg.phases); break;
  } */
  if (msg.type === "snapshot") {
    RP.frames = msg.frames || [];
    RP.idx = Math.max(0, RP.frames.length - 1);
    RP.active = false;
    feedEl.innerHTML = ""; S.seq = 0; S.lastPhase = null;
    setRoster(msg.roster); setHeader(msg.header); setPhases(msg.phases); S.view = msg.view;
    msg.feed.forEach(addEvent); scrollFeed(true);
    updateReplayUI();
    return;
  }
  RP.frames.push(msg);
  if (!RP.active) {
    RP.idx = RP.frames.length - 1;
    applyFrame(msg);
  }
  updateReplayUI();
}

// ------------------------------------------------------------------ header / phases / roster
function setHeader(h) {
  S.header = h;
  $("title").textContent = h.title || "";
  $("banner").textContent = h.banner || "";
  $("sub").textContent = h.sub || "";
  $("pot").textContent = `₩${(h.pot || 0).toLocaleString()}`;
  document.title = `${h.title || "Squid Game"} · Agentic Squid Game`;
  $("rp-new").hidden = !h.can_restart;
  setPhases(S.phases);
}
const SHORT = { rlgl: "RED LIGHT", homeroom1: "HOMEROOM", tug: "TUG OF WAR", homeroom2: "HOMEROOM", tower: "TOWER" };
function setPhases(list) {
  S.phases = list || [];
  const ol = $("phases"); ol.innerHTML = "";
  const lobby = document.createElement("li"); lobby.textContent = "LOBBY";
  lobby.className = S.header.phase === "lobby" ? "live" : "done"; ol.appendChild(lobby);
  S.phases.forEach(p => { const li = document.createElement("li"); li.textContent = SHORT[p.slug] || p.title; li.className = p.status; ol.appendChild(li); });
  const res = document.createElement("li"); res.textContent = "RESULTS";
  res.className = S.header.phase === "results" ? "live" : "next"; ol.appendChild(res);
}
function setRoster(list) {
  S.rosterList = list || [];
  S.roster = {}; S.rosterList.forEach(a => S.roster[a.id] = a);
  const el = $("roster"); el.innerHTML = "";
  S.rosterList.forEach(a => {
    const d = document.createElement("div");
    d.className = `chip ${a.status}`;
    d.title = `${a.short} ${a.name}\n` + Object.entries(a.traits).map(([k, v]) => `${k}: ${v}`).join("\n");
    const st = a.status === "winner" ? "♛ WINNER" : a.status === "runner-up" ? "RUNNER-UP" : a.alive ? "ALIVE" : `OUT · ${PHASE_SHORT[a.eliminated_in] || ""}`;
    d.innerHTML = `<span class="sq" style="background:${a.color}"></span><div><div class="num">${a.short}</div>
      <div class="nm">${esc(a.name)}</div><div class="st" style="color:${a.alive ? "var(--green)" : a.status === "winner" ? "var(--gold)" : "var(--dim)"}">${esc(st)}</div></div>
      ${a.connected === undefined ? "" : `<span class="dot ${a.connected ? "" : "off"}" title="${a.connected ? "agent connected" : "agent disconnected"}"></span>`}`;
    el.appendChild(d);
  });
  renderTraits();
}

// ------------------------------------------------------------------ feed
const CH_COLORS = { triangle: "var(--teal)", circle: "var(--pink)", bribe: "var(--gold)", dm: "#b478ff", jury: "var(--gold)",
                    mingle: "var(--pink)", alliance: "var(--gold)", note: "var(--dim)" };
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function addEvent(e) {
  if (e.seq && e.seq <= S.seq) return;
  S.seq = Math.max(S.seq, e.seq || 0);
  if (e.phase && e.phase !== S.lastPhase) {
    S.lastPhase = e.phase;
    const d = document.createElement("div"); d.className = "ev phase-divider";
    d.textContent = `── ${(SHORT[e.phase] || e.phase).toUpperCase()} ──`; feedEl.appendChild(d);
  }
  const a = e.who ? S.roster[e.who] : null;
  const d = document.createElement("div");
  d.className = `ev ${e.kind}${e.private ? " private" : ""}`;
  if (e.kind === "system") {
    d.innerHTML = esc(e.text);
    if (e.color) d.style.color = e.color;
  } else {
    const who = a ? `<span class="who" style="color:${a.color}">${a.short} ${esc(a.name)}</span>` : "";
    const ch = e.channel && e.channel !== "public" ? `<span class="ch" style="color:${CH_COLORS[e.channel] || "var(--dim)"}">${esc(e.channel)}</span>` : "";
    const pre = e.kind === "reason" ? "🎥 " : "";
    d.innerHTML = `${who}${ch}<div>${pre}${esc(e.text)}</div>`;
  }
  feedEl.appendChild(d);
  while (feedEl.children.length > 1500) feedEl.removeChild(feedEl.firstChild);
  scrollFeed();
}
function scrollFeed(force) {
  if (stick || force) { feedEl.scrollTop = feedEl.scrollHeight; $("jump").hidden = true; }
  else $("jump").hidden = false;
}
feedEl.addEventListener("scroll", () => {
  stick = feedEl.scrollTop + feedEl.clientHeight >= feedEl.scrollHeight - 30;
  if (stick) $("jump").hidden = true;
});
$("jump").onclick = () => { stick = true; scrollFeed(true); };

// ------------------------------------------------------------------ toggles (R / P / T)
function toggle(cls, btn) { document.body.classList.toggle(cls); $(btn).classList.toggle("on"); scrollFeed(); }
function toggleTraits() { const o = $("traits"); o.hidden = !o.hidden; $("t-traits").classList.toggle("on", !o.hidden); }
$("t-reason").onclick = () => toggle("hide-reason", "t-reason");
$("t-private").onclick = () => toggle("hide-private", "t-private");
$("t-traits").onclick = toggleTraits;
document.querySelector("[data-close]").onclick = toggleTraits;
document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT") return;
  const k = e.key.toLowerCase();
  if (k === "r") toggle("hide-reason", "t-reason");
  else if (k === "p") toggle("hide-private", "t-private");
  else if (k === "t") toggleTraits();
});

const TRAITS = ["kindness", "foresight", "confidence", "leadership", "trust", "friendly", "sarcasm", "openness", "pedantic"];
const ABBR = { kindness: "KIN", foresight: "FOR", confidence: "CON", leadership: "LEA", trust: "TRU", friendly: "FRI", sarcasm: "SAR", openness: "OPE", pedantic: "PED" };
function renderTraits() {
  const t = $("traits-table");
  t.innerHTML = `<tr><th></th>${TRAITS.map((k, i) => `<th class="${i >= 5 ? "comm" : ""}" title="${k}">${ABBR[k]}</th>`).join("")}</tr>` +
    S.rosterList.map(a => `<tr class="${a.alive ? "" : "out"}"><td class="name"><span class="sq" style="display:inline-block;width:12px;height:12px;background:${a.color};border-radius:2px;margin-right:6px"></span>${a.short} ${esc(a.name)}</td>` +
      TRAITS.map((k, i) => `<td><div class="bar ${i >= 5 ? "comm" : ""}"><i style="width:${a.traits[k] * 10}%"></i></div><span>${a.traits[k]}</span></td>`).join("") + "</tr>").join("");
}

// ------------------------------------------------------------------ render loop
function frame() {
  const dpr = window.devicePixelRatio || 1;
  if (canvas.width !== W * dpr) { canvas.width = W * dpr; canvas.height = H * dpr; }
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = C.bg; g.fillRect(0, 0, W, H);
  const draw = VIEWS[S.view.type] || drawLobby;
  try { draw(g, S.view, S.roster); } catch (err) { console.error(err); txt(g, "view error: " + err.message, 20, 30, { color: C.red }); }
  requestAnimationFrame(frame);
}

// ------------------------------------------------------------------ Pre-Game Setup & Replay Loader
async function openSetupModal() {
  $("setup-modal").hidden = false;
  try {
    const r = await (await fetch("/api/tournaments")).json();
    const sel = $("cfg-replay-list");
    sel.innerHTML = (r.tournaments || []).map(t => `<option value="${esc(t.name)}">${esc(t.name)}${t.finished ? " (completed)" : " (in progress)"}</option>`).join("")
      || `<option value="">No saved runs found</option>`;
  } catch (e) {}
}
$("t-setup").onclick = openSetupModal;
$("setup-close").onclick = () => { $("setup-modal").hidden = true; };
$("tab-new").onclick = () => { $("pane-new").style.display = "grid"; $("pane-replay").style.display = "none"; $("tab-new").style.background = "#249f9c"; $("tab-replay").style.background = "#1e1e2c"; };
$("tab-replay").onclick = () => { $("pane-new").style.display = "none"; $("pane-replay").style.display = "grid"; $("tab-replay").style.background = "#249f9c"; $("tab-new").style.background = "#1e1e2c"; };

$("btn-start-new").onclick = async () => {
  await fetch("/api/setup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: "new",
      tournament: $("cfg-name").value.trim() || "live_showcase",
      players: Number($("cfg-players").value) || 8,
      homeroom_rounds: Number($("cfg-hr-rounds").value) || 5,
      speed: Number($("cfg-speed").value) || 1,
      hide_secrets: $("cfg-privacy").value === "private",
    }),
  });
  $("setup-modal").hidden = true;
};

$("btn-load-replay").onclick = async () => {
  const name = $("cfg-replay-list").value;
  if (!name) return;
  await fetch("/api/setup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "replay", tournament: name }),
  });
  $("setup-modal").hidden = true;
};

fetch("/api/state").then(r => r.json()).then(st => { if (st && st.ready === false) openSetupModal(); }).catch(() => {});

connect();
requestAnimationFrame(frame);