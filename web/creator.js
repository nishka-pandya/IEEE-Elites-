/* Player creator: the pre-game setup screen. Build 2-12 players (face, colour, name, number,
   personality sliders), then POST them to /api/setup; the server starts one agent process per player.
   Also holds the "Load Previous Replay" tab. */
"use strict";

const CR = { meta: null, cast: [], sel: -1, defaults: null, loaded: false };
const CR_STORE = "squid.creator.v1";
const LEVEL = v => (v <= 3 ? 0 : v <= 6 ? 1 : 2);
const LEVEL_NAME = ["low", "mid", "high"];

/* Random players: an archetype tilts the sliders and picks a fitting nickname and face. */
const ARCHETYPES = [
  { key: "saint", adj: ["Gentle", "Sunny", "Honest", "Sweet", "Kind", "Golden"], noun: ["Dove", "Heart", "Lamb", "Bear", "Soul", "Angel"],
    faces: ["lovestruck", "smiley", "starry"], t: { kindness: [8, 10], trust: [7, 10], friendly: [7, 10], sarcasm: [0, 2] } },
  { key: "schemer", adj: ["Sly", "Silent", "Cold", "Velvet", "Crooked", "Shady"], noun: ["Fox", "Viper", "Shark", "Raven", "Jackal", "Snake"],
    faces: ["masked", "shades", "wink", "pirate"], t: { kindness: [0, 3], foresight: [7, 10], trust: [0, 3], openness: [1, 4] } },
  { key: "leader", adj: ["Big", "Iron", "Captain", "Bold", "Chief", "General"], noun: ["Lion", "Boss", "Hammer", "Wolf", "Eagle", "Tank"],
    faces: ["mustache", "shades", "grin"], t: { leadership: [8, 10], confidence: [7, 10], openness: [5, 8] } },
  { key: "wildcard", adj: ["Lucky", "Wild", "Dizzy", "Random", "Loose", "Cosmic"], noun: ["Dice", "Joker", "Comet", "Goose", "Spark", "Gremlin"],
    faces: ["silly", "alien", "cyclops", "shocked"], t: {} },
  { key: "pedant", adj: ["Precise", "Prof.", "Exact", "Proper", "Dr.", "Strict"], noun: ["Owl", "Ruler", "Clock", "Footnote", "Index", "Abacus"],
    faces: ["nerd", "robot"], t: { pedantic: [8, 10], foresight: [6, 9], friendly: [2, 5], sarcasm: [3, 6] } },
  { key: "comic", adj: ["Snarky", "Cheeky", "Dry", "Witty", "Grinning", "Smug"], noun: ["Monkey", "Clown", "Parrot", "Imp", "Weasel", "Cat"],
    faces: ["silly", "wink", "grin", "cat"], t: { sarcasm: [8, 10], friendly: [6, 9], confidence: [5, 8] } },
  { key: "nervous", adj: ["Shaky", "Quiet", "Timid", "Jumpy", "Sleepy", "Little"], noun: ["Mouse", "Rabbit", "Bean", "Pebble", "Sparrow", "Moth"],
    faces: ["sleepy", "shocked", "smiley"], t: { confidence: [0, 3], leadership: [0, 3], trust: [3, 7] } },
];
const ri = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
const pick = arr => arr[Math.floor(Math.random() * arr.length)];

function crTraitNames() { return CR.meta ? CR.meta.order : ["kindness", "foresight", "confidence", "leadership", "trust", "friendly", "sarcasm", "openness", "pedantic"]; }
function crIsComm(t) { return CR.meta ? CR.meta.communication.includes(t) : ["friendly", "sarcasm", "openness", "pedantic"].includes(t); }

function crRandomPlayer(taken = CR.cast) {
  const ar = pick(ARCHETYPES);
  const traits = {};
  crTraitNames().forEach(t => { const r = ar.t[t]; traits[t] = r ? ri(r[0], r[1]) : ri(1, 9); });
  const usedNames = new Set(taken.map(p => p.name)), usedNums = new Set(taken.map(p => p.number));
  const usedIcons = new Set(taken.map(p => p.icon)), usedCols = new Set(taken.map(p => p.color));
  let name = "", tries = 0;
  do { name = `${pick(ar.adj)} ${pick(ar.noun)}`; } while (usedNames.has(name) && ++tries < 30);
  let number; do { number = ri(1, 456); } while (usedNums.has(number));
  const icons = (CR.meta && CR.meta.icons) || FACES.map(f => f.id);
  const icon = ar.faces.find(f => !usedIcons.has(f)) || icons.find(f => !usedIcons.has(f)) || pick(icons);
  const cols = (CR.meta && CR.meta.colors) || ["#ed1b76"];
  const color = cols.find(c => !usedCols.has(c)) || pick(cols);
  return { name, number, color, icon, traits };
}

// ------------------------------------------------------------------ persistence (best effort)
function crSave() {
  try {
    localStorage.setItem(CR_STORE, JSON.stringify({
      cast: CR.cast, settings: {
        name: $("cfg-name").value, hr: $("cfg-hr-rounds").value, speed: $("cfg-speed").value,
        privacy: $("cfg-privacy").value, brain: $("cfg-brain").value, thinking: $("cfg-thinking").checked,
      },
    }));
  } catch (e) { /* storage unavailable: the draft just isn't remembered */ }
}
function crLoad() {
  try {
    const d = JSON.parse(localStorage.getItem(CR_STORE) || "null");
    if (!d) return null;
    if (Array.isArray(d.cast)) CR.cast = d.cast.filter(p => p && typeof p === "object").slice(0, 12);
    return d.settings || null;
  } catch (e) { return null; }
}

// ------------------------------------------------------------------ cast grid
function crMax() { return (CR.meta && CR.meta.max_agents) || 12; }
function crCardHTML(p, i) {
  const bars = crTraitNames().map(t => `<i class="${crIsComm(t) ? "comm" : ""}" style="height:${Math.max(8, (p.traits[t] ?? 5) * 10)}%" title="${t}: ${p.traits[t]}"></i>`).join("");
  return `<button class="x" data-del="${i}" title="Remove">✕</button>
    <img class="face" alt="" src="${faceURL(p.icon, p.color, 136)}">
    <div class="pnum">#${String(p.number).padStart(3, "0")}</div>
    <div class="pname">${esc(p.name)}</div>
    <div class="minibars">${bars}</div>`;
}
function crRenderGrid() {
  const grid = $("cast-grid");
  grid.innerHTML = "";
  CR.cast.forEach((p, i) => {
    const d = document.createElement("div");
    d.className = `pcard${i === CR.sel ? " sel" : ""}`;
    d.dataset.i = i;
    d.innerHTML = crCardHTML(p, i);
    d.onclick = e => {
      if (e.target.dataset.del != null) { crDelete(Number(e.target.dataset.del)); return; }
      crSelect(i);
    };
    grid.appendChild(d);
  });
  const full = CR.cast.length >= crMax();
  const add = document.createElement("div");
  add.className = `pcard add${full ? " full" : ""}`;
  add.innerHTML = full ? `<b>✓</b>Roster full (${crMax()})` : `<b>+</b>Add player`;
  add.onclick = () => { if (!full) crAdd(); };
  grid.appendChild(add);
  $("cast-count").textContent = CR.cast.length;
  $("cast-max").textContent = crMax();
}
function crRefreshCard(i) {
  const d = $("cast-grid").querySelector(`.pcard[data-i="${i}"]`);
  if (d) d.innerHTML = crCardHTML(CR.cast[i], i);
}

function crAdd() {
  if (CR.cast.length >= crMax()) return;
  CR.cast.push(crRandomPlayer());
  CR.sel = CR.cast.length - 1;
  crRenderGrid(); crRenderEditor(); crSave();
  const g = $("cast-grid"); g.scrollTop = g.scrollHeight;
}
function crDelete(i) {
  CR.cast.splice(i, 1);
  CR.sel = Math.min(CR.sel, CR.cast.length - 1);
  crRenderGrid(); crRenderEditor(); crSave();
}
function crSelect(i) {
  CR.sel = i;
  $("cast-grid").querySelectorAll(".pcard").forEach(c => c.classList.toggle("sel", Number(c.dataset.i) === i && !c.classList.contains("add")));
  crRenderEditor();
}

// ------------------------------------------------------------------ editor
function crDrawPreview(p) {
  const c = $("ed-face"), dpr = Math.min(2, window.devicePixelRatio || 1), s = 132;
  c.width = c.height = s * dpr;
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, s, s);
  if (!p) return;
  g.fillStyle = p.color;
  g.beginPath(); g.roundRect ? g.roundRect(6, 6, s - 12, s - 12, 20) : g.rect(6, 6, s - 12, s - 12); g.fill();
  g.lineWidth = 5; g.strokeStyle = "#000"; g.stroke();
  g.globalAlpha = .18; g.fillStyle = "#fff";
  g.beginPath(); g.ellipse(s * .35, s * .22, s * .22, s * .07, -.3, 0, Math.PI * 2); g.fill(); g.globalAlpha = 1;
  drawFace(g, s / 2, s / 2, s * .8, p.icon);
}
function crRenderEditor() {
  const ed = $("editor"), p = CR.cast[CR.sel];
  ed.classList.toggle("empty", !p);
  const show = p || { name: "", number: "", color: "#33334a", icon: "smiley", traits: {} };
  crDrawPreview(p ? show : null);
  $("ed-badge").textContent = p ? `#${String(p.number).padStart(3, "0")}` : "—";
  $("ed-name").value = show.name;
  $("ed-number").value = show.number;
  // colours
  const cols = (CR.meta && CR.meta.colors) || [];
  $("ed-colors").innerHTML = cols.map(c => `<button data-c="${c}" class="${c.toLowerCase() === String(show.color).toLowerCase() ? "on" : ""}" style="background:${c}" title="${c}"></button>`).join("") +
    `<input id="ed-color-custom" type="color" value="${/^#[0-9a-f]{6}$/i.test(show.color) ? show.color : "#ed1b76"}" title="Custom colour">`;
  $("ed-colors").querySelectorAll("button").forEach(b => b.onclick = () => crSet({ color: b.dataset.c }, true));
  $("ed-color-custom").oninput = e => crSet({ color: e.target.value }, false);
  $("ed-color-custom").onchange = () => crRenderEditor();
  // faces
  $("ed-icons").innerHTML = FACES.map(f => `<button data-icon="${f.id}" class="${f.id === show.icon ? "on" : ""}" title="${f.label}"><img class="face" alt="${f.label}" src="${faceURL(f.id, show.color, 64)}"></button>`).join("");
  $("ed-icons").querySelectorAll("button").forEach(b => b.onclick = () => crSet({ icon: b.dataset.icon }, true));
  // sliders
  const meta = CR.meta || { personality: [], communication: [], text: {} };
  const slider = t => {
    const v = show.traits[t] ?? 5, lv = LEVEL(v);
    return `<div class="slider ${crIsComm(t) ? "comm" : ""}" data-t="${t}">
      <div class="top"><span class="nm">${t}</span><input type="range" min="0" max="10" step="1" value="${v}">
      <span class="val">${v}</span><span class="lvl ${LEVEL_NAME[lv]}">${LEVEL_NAME[lv]}</span></div>
      <div class="desc">${esc((meta.text[t] || [])[lv] || "")}</div></div>`;
  };
  $("ed-personality").innerHTML = meta.personality.map(slider).join("");
  $("ed-communication").innerHTML = meta.communication.map(slider).join("");
  ed.querySelectorAll(".slider").forEach(row => {
    const t = row.dataset.t, inp = row.querySelector("input");
    inp.oninput = () => {
      const p2 = CR.cast[CR.sel]; if (!p2) return;
      const v = Number(inp.value), lv = LEVEL(v);
      p2.traits[t] = v;
      row.querySelector(".val").textContent = v;
      const tag = row.querySelector(".lvl"); tag.className = `lvl ${LEVEL_NAME[lv]}`; tag.textContent = LEVEL_NAME[lv];
      row.querySelector(".desc").textContent = (meta.text[t] || [])[lv] || "";
      crRefreshCard(CR.sel); crSave();
    };
  });
}
function crSet(patch, rerender) {
  const p = CR.cast[CR.sel]; if (!p) return;
  Object.assign(p, patch);
  crRefreshCard(CR.sel);
  if (rerender) crRenderEditor();
  else { crDrawPreview(p); $("ed-badge").textContent = `#${String(p.number).padStart(3, "0")}`; }
  crSave();
}
$("ed-name").oninput = e => crSet({ name: e.target.value.slice(0, 24) }, false);
$("ed-name-rand").onclick = () => { const r = crRandomPlayer(); crSet({ name: r.name }, true); };
$("ed-number").oninput = e => {
  const n = parseInt(e.target.value, 10);
  const dup = CR.cast.some((q, i) => i !== CR.sel && q.number === n);
  e.target.style.borderColor = !n || n < 1 || n > 999 || dup ? "var(--red)" : "";
  if (n >= 1 && n <= 999) crSet({ number: n }, false);
};
$("ed-randomize").onclick = () => {
  if (!CR.cast[CR.sel]) return;
  const others = CR.cast.filter((_, i) => i !== CR.sel);
  CR.cast[CR.sel] = crRandomPlayer(others);
  crRefreshCard(CR.sel); crRenderEditor(); crSave();
};
$("ed-delete").onclick = () => { if (CR.cast[CR.sel]) crDelete(CR.sel); };

// ------------------------------------------------------------------ toolbar
$("btn-random").onclick = () => {
  const n = Math.max(2, Math.min(crMax() - 1, parseInt($("rand-n").value, 10) || 8));
  $("rand-n").value = n;
  if (CR.cast.length && !confirm(`Replace the current ${CR.cast.length} player(s) with ${n} random players?`)) return;
  CR.cast = [];
  for (let i = 0; i < n; i++) CR.cast.push(crRandomPlayer());
  CR.sel = 0;
  crRenderGrid(); crRenderEditor(); crSave();
};
$("btn-presets").onclick = async () => {
  try {
    const r = await (await fetch("/api/presets")).json();
    if (!r.agents || !r.agents.length) { crError(r.error || "No example cast (agents.json) found."); return; }
    if (CR.cast.length && !confirm(`Replace the current ${CR.cast.length} player(s) with the example cast?`)) return;
    CR.cast = r.agents.slice(0, crMax()).map(a => ({ name: a.name, number: a.number, color: a.color, icon: a.icon || "smiley", traits: { ...a.traits } }));
    CR.sel = 0;
    crRenderGrid(); crRenderEditor(); crSave();
  } catch (e) { crError("Could not reach the server."); }
};
$("btn-clear").onclick = () => {
  if (CR.cast.length && !confirm("Remove all players?")) return;
  CR.cast = []; CR.sel = -1;
  crRenderGrid(); crRenderEditor(); crSave();
};
["cfg-name", "cfg-hr-rounds", "cfg-speed", "cfg-privacy", "cfg-brain", "cfg-thinking"].forEach(id => $(id).addEventListener("change", crSave));

// ------------------------------------------------------------------ start
function crError(msg) { $("setup-error").textContent = msg || ""; }
async function crStart(force = false) {
  crError("");
  if (CR.cast.length < 2) { crError("Add at least 2 players."); return; }
  const nums = CR.cast.map(p => p.number);
  const dup = nums.find((n, i) => nums.indexOf(n) !== i);
  if (dup != null) { crError(`Two players share number #${String(dup).padStart(3, "0")}.`); return; }
  const btn = $("btn-start-new");
  btn.disabled = true; btn.textContent = "STARTING…";
  try {
    const body = {
      mode: "new", force,
      tournament: $("cfg-name").value.trim() || "showcase",
      homeroom_rounds: Number($("cfg-hr-rounds").value) || 5,
      speed: Number($("cfg-speed").value) || 1,
      hide_secrets: $("cfg-privacy").value === "private",
      brain: $("cfg-brain").value, thinking: $("cfg-thinking").checked,
      agents: CR.cast.map(p => ({ name: p.name.trim(), number: p.number, color: p.color, icon: p.icon, traits: p.traits })),
    };
    const r = await fetch("/api/setup", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 409 && j.confirm) {
      if (confirm(j.error || "A tournament is still running. Stop it and start this one?")) return crStart(true);
      return;
    }
    if (!r.ok) { crError(j.error || `Server said ${r.status}.`); return; }
    crSave();
    closeSetup();
  } catch (e) {
    crError("Could not reach the server.");
  } finally {
    btn.disabled = false; btn.textContent = "START GAME ▶";
  }
}
$("btn-start-new").onclick = () => crStart(false);

// ------------------------------------------------------------------ open / close / tabs
async function crInit() {
  if (CR.loaded) return;
  try { CR.meta = await (await fetch("/api/traits")).json(); } catch (e) { CR.meta = null; }
  const saved = crLoad();
  let st = {};
  try { st = await (await fetch("/api/state")).json(); } catch (e) {}
  const d = st.defaults || {};
  const brain = $("cfg-brain");
  if (!d.has_api_key && d.brain !== undefined) {
    brain.querySelector('option[value="haiku"]').textContent = "Claude Haiku (needs ANTHROPIC_API_KEY)";
  }
  brain.value = d.brain || "haiku";
  $("cfg-thinking").checked = !!d.thinking;
  if (saved) {
    if (saved.name) $("cfg-name").value = saved.name;
    if (saved.hr) $("cfg-hr-rounds").value = saved.hr;
    if (saved.speed) $("cfg-speed").value = saved.speed;
    if (saved.privacy) $("cfg-privacy").value = saved.privacy;
    if (saved.brain && (saved.brain === "mock" || d.has_api_key !== false)) brain.value = saved.brain;
  }
  $("rand-n").max = crMax() - 1;
  CR.sel = CR.cast.length ? 0 : -1;
  CR.loaded = true;
  crRenderGrid(); crRenderEditor();
}
function crTab(which) {
  $("tab-new").classList.toggle("on", which === "new");
  $("tab-replay").classList.toggle("on", which === "replay");
  $("pane-new").hidden = which !== "new";
  $("pane-replay").hidden = which !== "replay";
}
async function openSetupModal() {
  $("setup-modal").hidden = false;
  crError("");
  await crInit();
  try {
    const r = await (await fetch("/api/tournaments")).json();
    $("cfg-replay-list").innerHTML = (r.tournaments || []).map(t => `<option value="${esc(t.name)}">${esc(t.name)}${t.finished ? " (completed)" : " (in progress)"}</option>`).join("")
      || `<option value="">No saved runs found</option>`;
  } catch (e) {}
}
function closeSetup() { $("setup-modal").hidden = true; }
$("t-setup").onclick = openSetupModal;
$("setup-close").onclick = closeSetup;
$("tab-new").onclick = () => crTab("new");
$("tab-replay").onclick = () => crTab("replay");
$("btn-load-replay").onclick = async () => {
  const name = $("cfg-replay-list").value;
  if (!name) return;
  const r = await fetch("/api/setup", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: "replay", tournament: name }) });
  if (r.ok) closeSetup();
};

fetch("/api/state").then(r => r.json()).then(st => { if (st && st.ready === false) openSetupModal(); }).catch(() => {});
