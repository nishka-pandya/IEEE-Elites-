/* Spectator client: one WebSocket to the server, everything else is drawing. */
"use strict";

const S = { header: {}, view: { type: "lobby" }, roster: {}, rosterList: [], phases: [], seq: 0, lastPhase: null };
const $ = id => document.getElementById(id);
const canvas = $("board"), g = canvas.getContext("2d");
const feedEl = $("feed");
let stick = true;           // auto-scroll the feed unless the user scrolled up

// ------------------------------------------------------------------ websocket
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/watch`);
  ws.onopen = () => setConn(true);
  ws.onclose = () => { setConn(false); setTimeout(connect, 1500); };
  ws.onmessage = m => handle(JSON.parse(m.data));
}
function setConn(on) { const c = $("conn"); c.className = `conn ${on ? "on" : "off"}`; c.textContent = on ? "● live" : "● reconnecting…"; }

function handle(msg) {
  switch (msg.type) {
    case "snapshot":
      feedEl.innerHTML = ""; S.seq = 0; S.lastPhase = null;
      setRoster(msg.roster); setHeader(msg.header); setPhases(msg.phases); S.view = msg.view;
      msg.feed.forEach(addEvent); scrollFeed(true); break;
    case "event": addEvent(msg.event); break;
    case "view": S.view = msg.view; break;
    case "header": setHeader(msg.header); break;
    case "roster": setRoster(msg.roster); break;
    case "phases": setPhases(msg.phases); break;
  }
}

// ------------------------------------------------------------------ header / phases / roster
function setHeader(h) {
  S.header = h;
  $("title").textContent = h.title || "";
  $("banner").textContent = h.banner || "";
  $("sub").textContent = h.sub || "";
  $("pot").textContent = `₩${(h.pot || 0).toLocaleString()}`;
  document.title = `${h.title || "Squid Game"} · Agentic Squid Game`;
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
connect();
requestAnimationFrame(frame);
