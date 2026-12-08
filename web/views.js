/* Canvas views, one per phase. Same look as the pygame viewer: dark grid, neon player blocks. */
"use strict";

const W = 880, H = 620;
const C = {
  bg: "#0e0e14", grid: "#1c1c28", text: "#e1e1eb", dim: "#78788c", pink: "#ed1b76", teal: "#249f9c",
  gold: "#f5c846", green: "#3cdc78", red: "#eb3c3c", panel: "#161620", edge: "#323246", wall: "#2a2a3a",
};
const MONO = 'Consolas, Menlo, "DejaVu Sans Mono", monospace';
const GROUP_COLORS = ["#f5c846", "#64dcdc", "#b478ff", "#ff8c46", "#5adc78", "#ff6496"];
/* Same colour for the same group everywhere (board, legend, Alliances tab): picked from the group id number. */
function groupColor(gid, i = 0) {
  const n = parseInt(String(gid || "").replace(/\D/g, ""), 10);
  return GROUP_COLORS[((isNaN(n) ? i : n - 1) % GROUP_COLORS.length + GROUP_COLORS.length) % GROUP_COLORS.length];
}

// ------------------------------------------------------------------ helpers
function font(size, bold) { return `${bold ? "bold " : ""}${size}px ${MONO}`; }
function txt(g, s, x, y, o = {}) {
  g.font = o.font || font(13); g.fillStyle = o.color || C.text;
  g.textAlign = o.align || "left"; g.textBaseline = o.base || "alphabetic";
  g.fillText(String(s), x, y);
}
function shade(hex, f) {
  const n = parseInt(hex.slice(1), 16);
  const r = Math.round(((n >> 16) & 255) * f), gg = Math.round(((n >> 8) & 255) * f), b = Math.round((n & 255) * f);
  return `rgb(${r},${gg},${b})`;
}
function gridLines(g, x, y, w, h, cell) {
  g.strokeStyle = C.grid; g.lineWidth = 1; g.beginPath();
  for (let i = x; i <= x + w + 0.1; i += cell) { g.moveTo(Math.round(i) + .5, y); g.lineTo(Math.round(i) + .5, y + h); }
  for (let j = y; j <= y + h + 0.1; j += cell) { g.moveTo(x, Math.round(j) + .5); g.lineTo(x + w, Math.round(j) + .5); }
  g.stroke();
}
function roundRect(g, x, y, w, h, r) { g.beginPath(); g.roundRect ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h); }
function block(g, a, x, y, size, o = {}) {
  if (!a) return;
  const s = size, h = s / 2;
  g.save();
  if (o.alpha != null) g.globalAlpha = o.alpha;
  if (o.glow) { g.strokeStyle = o.glow; g.lineWidth = 2; roundRect(g, x - h - 4, y - h - 4, s + 8, s + 8, 5); g.stroke(); }
  g.fillStyle = o.dead ? shade(a.color, .25) : a.color; roundRect(g, x - h, y - h, s, s, 4); g.fill();
  g.strokeStyle = "#000"; g.lineWidth = 2; roundRect(g, x - h, y - h, s, s, 4); g.stroke();
  if (a.icon && typeof drawFace === "function" && s >= 14) {
    g.save(); if (o.dead) g.globalAlpha *= .45; drawFace(g, x, y, s * .86, a.icon); g.restore();
  }
  if (o.dead) {
    g.strokeStyle = C.red; g.lineWidth = 3; g.beginPath();
    g.moveTo(x - h + 2, y - h + 2); g.lineTo(x + h - 2, y + h - 2); g.moveTo(x + h - 2, y - h + 2); g.lineTo(x - h + 2, y + h - 2); g.stroke();
  }
  if (o.label !== false) txt(g, a.short, x, y + h + 13, { font: font(11), color: o.dead ? C.dim : C.text, align: "center" });
  g.restore();
}
function lerp(a, b, t) { return a + (b - a) * t; }
const UNKNOWN = { short: "???", color: "#555566", name: "?" };
const PHASE_SHORT = { "Red Light, Green Light": "RLGL", "Homeroom 1": "HR 1", "Tug of War": "TUG", "Homeroom 2": "HR 2", "The Tower": "TOWER" };
function clipText(g, s, maxW) { s = String(s); if (g.measureText(s).width <= maxW) return s; while (s.length > 1 && g.measureText(s + "…").width > maxW) s = s.slice(0, -1); return s + "…"; }

// animation memory that survives between frames (reset when the view type changes)
const anim = { type: null };
function animFor(type) { if (anim.type !== type) { for (const k in anim) delete anim[k]; anim.type = type; } return anim; }

// ------------------------------------------------------------------ LOBBY
function drawLobby(g, v, R) {
  const A = animFor("lobby"); A.t = (A.t || 0) + 1;
  const ids = v.expected || Object.keys(R);
  const conn = new Set(v.connected || []);
  txt(g, "WAITING FOR AGENTS", W / 2, 70, { font: font(26, true), color: C.pink, align: "center" });
  txt(g, `${conn.size} / ${ids.length} connected`, W / 2, 100, { font: font(15), color: C.dim, align: "center" });
  const cols = Math.min(6, ids.length), rows = Math.ceil(ids.length / cols);
  const cw = 130, ch = 140, x0 = W / 2 - (cols * cw) / 2, y0 = 150;
  ids.forEach((id, i) => {
    const a = R[id] || UNKNOWN, cx = x0 + (i % cols) * cw + cw / 2, cy = y0 + Math.floor(i / cols) * ch + 40;
    const on = conn.has(id);
    const pulse = .35 + .25 * Math.sin(A.t / 12 + i);
    block(g, a, cx, cy, 44, { alpha: on ? 1 : pulse, glow: on ? C.green : null, label: false });
    txt(g, a.short, cx, cy + 42, { font: font(13, true), color: on ? C.text : C.dim, align: "center" });
    txt(g, (a.name || "").slice(0, 16), cx, cy + 58, { font: font(11), color: C.dim, align: "center" });
    txt(g, on ? "READY" : "waiting…", cx, cy + 74, { font: font(10), color: on ? C.green : C.dim, align: "center" });
  });
  txt(g, "The server starts one agent process per player; each connects over WebSocket.", W / 2, H - 30, { font: font(12), color: C.dim, align: "center" });
}

// ------------------------------------------------------------------ SETUP (before a tournament exists)
function drawSetup(g, v, R) {
  const A = animFor("setup"); A.t = (A.t || 0) + 1;
  txt(g, "CREATE YOUR PLAYERS", W / 2, 120, { font: font(30, true), color: C.pink, align: "center" });
  txt(g, "Open ⚙ Setup to build a cast of 2–12 agents, then start the games.", W / 2, 156, { font: font(14), color: C.dim, align: "center" });
  const ids = (typeof FACES !== "undefined" ? FACES : []).map(f => f.id);
  const cols = ["#ed1b76", "#249f9c", "#f5c846", "#b478ff", "#ff8c46", "#5adc78", "#64dcdc", "#ff6496", "#9b8cff"];
  const n = Math.min(9, ids.length), sp = 78, x0 = W / 2 - ((n - 1) * sp) / 2;
  for (let i = 0; i < n; i++) {
    const id = ids[(i + Math.floor(A.t / 90)) % ids.length];
    const y = 300 + Math.sin(A.t / 18 + i * .8) * 10;
    block(g, { short: "", color: cols[i % cols.length], icon: id }, x0 + i * sp, y, 54, { label: false });
  }
  txt(g, "○ △ □", W / 2, 420, { font: font(26, true), color: "#3a3a4e", align: "center" });
}

// ------------------------------------------------------------------ RED LIGHT, GREEN LIGHT
function drawRLGL(g, v, R) {
  const A = animFor("rlgl"); A.pos = A.pos || {}; A.t = (A.t || 0) + 1;
  const n = v.players.length, x0 = 58, y0 = 46, cell = 33, trackW = cell * v.track;
  const laneH = Math.min(44, (H - y0 - 70) / Math.max(1, n));
  gridLines(g, x0, y0, trackW, laneH * n, cell);
  const fx = x0 + trackW;
  for (let i = 0; i < laneH * n; i += 12) { g.fillStyle = (i / 12) % 2 ? C.red : C.text; g.fillRect(fx - 3, y0 + i, 6, 12); }
  for (let c = 0; c <= v.track; c += 5) txt(g, c, x0 + c * cell, y0 - 8, { font: font(11), color: C.dim, align: "center" });
  // doll
  const dx = fx + 62, dy = y0 + (laneH * n) / 2, mode = v.doll;
  const glow = { green: C.green, red: C.red, singing: C.gold }[mode] || C.green;
  g.strokeStyle = glow; g.lineWidth = 3; g.beginPath(); g.arc(dx, dy, 38, 0, Math.PI * 2); g.stroke();
  g.fillStyle = "#f09628"; roundRect(g, dx - 17, dy + 6, 34, 48, 6); g.fill();
  g.fillStyle = "#fad7aa"; g.beginPath(); g.arc(dx, dy - 8, 17, 0, Math.PI * 2); g.fill();
  g.fillStyle = "#1e1414"; roundRect(g, dx - 18, dy - 27, 36, 13, 5); g.fill();
  if (mode === "red") { g.fillStyle = "#000"; [-6, 6].forEach(o => { g.beginPath(); g.arc(dx + o, dy - 8, 3, 0, Math.PI * 2); g.fill(); }); }
  else { g.fillStyle = "#1e1414"; roundRect(g, dx - 17, dy - 21, 34, 19, 6); g.fill(); }
  txt(g, { green: "GREEN", red: "RED", singing: "♪ ♪ ♪" }[mode] || "", dx, dy - 52, { font: font(17, true), color: glow, align: "center" });
  [y0 - 26, y0 + laneH * n + 22].forEach(gy => { g.strokeStyle = C.pink; g.lineWidth = 3; g.beginPath(); g.arc(dx, gy, 10, 0, Math.PI * 2); g.stroke(); });
  // players
  const centers = {};
  v.players.forEach((p, i) => {
    const a = R[p.id] || UNKNOWN, ly = y0 + i * laneH + laneH / 2;
    A.pos[p.id] = A.pos[p.id] == null ? p.cell : lerp(A.pos[p.id], p.cell, .12);
    const px = Math.min(x0 + A.pos[p.id] * cell + cell / 2, fx + 4);
    centers[p.id] = [px, ly];
    if (p.steps != null && p.alive && !p.finished) txt(g, `+${p.steps}`, x0 - 30, ly + 4, { font: font(11), color: C.dim });
    block(g, a, px, ly, Math.min(24, laneH - 16), { dead: !p.alive, glow: p.finished ? C.green : null });
  });
  // shove arrows (fade)
  if (v.shove_seq !== A.shoveSeq) { A.shoveSeq = v.shove_seq; A.shoveT = 1; }
  if (A.shoveT > 0 && v.shoves) {
    A.shoveT = Math.max(0, A.shoveT - .006);
    g.save(); g.globalAlpha = Math.min(1, A.shoveT * 2); g.strokeStyle = C.pink; g.lineWidth = 3;
    v.shoves.forEach(([s, t]) => {
      if (!centers[s] || !centers[t]) return;
      const [x1, y1] = centers[s], [x2, y2] = centers[t];
      g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke();
      g.beginPath(); g.arc(x2, y2, 17, 0, Math.PI * 2); g.stroke();
      txt(g, "SHOVE", (x1 + x2) / 2, (y1 + y2) / 2 - 8, { font: font(10, true), color: C.pink, align: "center" });
    });
    g.restore();
  }
  // turn bar
  g.fillStyle = "#282837"; roundRect(g, x0, H - 34, trackW, 10, 4); g.fill();
  g.fillStyle = C.pink; roundRect(g, x0, H - 34, trackW * (v.turn / v.max_turns), 10, 4); g.fill();
  txt(g, `time ${v.turn}/${v.max_turns}`, x0 + trackW + 12, H - 25, { font: font(11), color: C.dim });
  txt(g, `slots ${v.finished.length}/${v.slots}`, x0, H - 44, { font: font(11), color: C.dim });
}

// ------------------------------------------------------------------ HOMEROOM
function drawHomeroom(g, v, R) {
  const A = animFor("homeroom"); A.pos = A.pos || {}; A.t = (A.t || 0) + 1;
  const rows = v.grid.length, cols = v.grid[0].length;
  const cell = Math.floor(Math.min((W - 60) / cols, (H - 110) / rows));
  const ox = Math.floor((W - cols * cell) / 2), oy = 30;
  // tiles
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    const t = v.grid[y][x], px = ox + x * cell, py = oy + y * cell;
    g.fillStyle = t === "#" ? C.wall : (t === "," ? "#0f2423" : "#14141e");
    g.fillRect(px, py, cell, cell);
    if (t === "#") { g.strokeStyle = "#20202c"; g.strokeRect(px + .5, py + .5, cell - 1, cell - 1); }
  }
  gridLines(g, ox, oy, cols * cell, rows * cell, cell);
  // room labels
  txt(g, "LOUNGE", ox + 4.5 * cell, oy + rows * cell + 22, { font: font(14, true), color: C.dim, align: "center" });
  txt(g, "open · crowded", ox + 4.5 * cell, oy + rows * cell + 38, { font: font(11), color: C.dim, align: "center" });
  txt(g, "KITCHEN", ox + 9.5 * cell, oy + rows * cell + 22, { font: font(14, true), color: C.teal, align: "center" });
  txt(g, "small · quiet", ox + 9.5 * cell, oy + rows * cell + 38, { font: font(11), color: C.dim, align: "center" });
  // spawn numbers (faint)
  Object.entries(v.spawn_spots || {}).forEach(([k, [x, y]]) => txt(g, k, ox + x * cell + 3, oy + y * cell + 11, { font: font(9), color: "#3a3a4e" }));
  const center = id => { const p = A.pos[id]; return p ? [ox + p[0] * cell + cell / 2, oy + p[1] * cell + cell / 2] : null; };
  // positions (smooth)
  v.agents.forEach(ag => {
    if (!ag.pos) return;
    const cur = A.pos[ag.id];
    A.pos[ag.id] = cur ? [lerp(cur[0], ag.pos[0], .18), lerp(cur[1], ag.pos[1], .18)] : [...ag.pos];
  });
  // groups: dashed links + coloured rings
  const ring = {};
  (v.groups || []).forEach((gr, i) => {
    const col = groupColor(gr.id, i);
    const pts = gr.members.map(center).filter(Boolean);
    g.save(); g.setLineDash([5, 5]); g.strokeStyle = col; g.lineWidth = 2; g.globalAlpha = .7; g.beginPath();
    pts.forEach((p, j) => j ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); if (pts.length > 2) g.closePath(); g.stroke(); g.restore();
    gr.members.forEach(m => ring[m] = col);
  });
  // mingle line (fades)
  if (v.mingle_seq !== A.mSeq) { A.mSeq = v.mingle_seq; A.mT = v.mingle ? 1 : 0; }
  if (A.mT > 0 && v.mingle) {
    const p1 = center(v.mingle[0]), p2 = center(v.mingle[1]);
    if (p1 && p2) {
      A.mT = Math.max(0, A.mT - .004);
      g.save(); g.globalAlpha = Math.min(1, A.mT * 2); g.strokeStyle = C.pink; g.lineWidth = 3;
      g.beginPath(); g.moveTo(p1[0], p1[1]); g.lineTo(p2[0], p2[1]); g.stroke();
      txt(g, "💬", (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2 - 6, { font: font(18), align: "center" });
      g.restore();
    }
  }
  // agents (fan out slightly when multiple agents share the same floor or tile)
  const size = Math.min(30, cell - 14);
  const tileGroups = {};
  v.agents.forEach(ag => {
    if (!ag.pos) return;
    const key =  `${ag.pos[0]},${ag.pos[1]}`;
    (tileGroups[key] = tileGroups[key] || []).push(ag.id);
  });
  v.agents.forEach(ag => {
    const c = center(ag.id); if (!c) return;
    const peers = ag.pos ? (tileGroups[`${ag.pos[0]},${ag.pos[1]}`] || []) : [];
    const idx = peers.indexOf(ag.id);
    const spread = peers.length > 1 ? cell * 0.22 : 0;      // fan-out distance when agents share a tile
    const angle = peers.length > 1 ? (idx / peers.length) * Math.PI * 2 : 0;
    const a = R[ag.id] || UNKNOWN;
    block(g, a, c[0] + Math.cos(angle) * spread, c[1] + Math.sin(angle) * spread, peers.length > 1 ? size * 0.82 : size, { 
      glow: ring[ag.id] || (ag.id === v.actor ? C.text : null), 
    });
  });
  // groups legend
  let ly = H - 18, lx = 16;
  txt(g, "GROUPS:", lx, ly, { font: font(12, true), color: C.dim }); lx += 70;
  if (!(v.groups || []).length) txt(g, "none yet", lx, ly, { font: font(12), color: C.dim });
  (v.groups || []).forEach((gr, i) => {
    const s = `${gr.id}: ${gr.members.map(m => (R[m] || UNKNOWN).short).join(" ")}`;
    txt(g, s, lx, ly, { font: font(12, true), color: groupColor(gr.id, i) });
    lx += g.measureText(s).width + 22;
  });
  txt(g, `round ${v.round}/${v.max_rounds}`, W - 16, H - 18, { font: font(12), color: C.dim, align: "right" });
}

// ------------------------------------------------------------------ TUG OF WAR
function drawTug(g, v, R) {
  const A = animFor("tug"); A.rope = A.rope == null ? v.rope : lerp(A.rope, v.rope, .08);
  const cx = W / 2, cy = 330, notch = 46;
  gridLines(g, 20, 40, W - 40, H - 80, 20);
  g.fillStyle = "#050508"; g.fillRect(cx - 55, cy + 32, 110, H - cy - 80);
  const teamCol = [C.teal, C.pink];
  [0, 1].forEach(t => {
    const x = t === 0 ? 34 : cx + 55, w = cx - 89;
    g.fillStyle = "#373746"; g.fillRect(x, cy + 32, w, 16);
    if (v.winner != null && v.winner !== t) { g.strokeStyle = C.red; g.lineWidth = 2; g.strokeRect(x, cy + 32, w, 16); }
    txt(g, `Team ${v.team_names[t]}`, x + w / 2, cy + 74, { font: font(16, true), color: teamCol[t], align: "center" });
    if (v.winner === t) txt(g, "WINNERS", x + w / 2, cy + 94, { font: font(12, true), color: C.gold, align: "center" });
  });
  for (let k = -v.win_at; k <= v.win_at; k++) {
    g.strokeStyle = Math.abs(k) === v.win_at ? C.red : C.dim; g.lineWidth = 2;
    g.beginPath(); g.moveTo(cx + k * notch, cy - 72); g.lineTo(cx + k * notch, cy - 58); g.stroke();
  }
  g.strokeStyle = C.gold; g.lineWidth = 1; g.beginPath(); g.moveTo(cx, cy - 82); g.lineTo(cx, cy + 26); g.stroke();
  const off = A.rope * notch;
  g.strokeStyle = "#be965a"; g.lineWidth = 6; g.beginPath(); g.moveTo(44, cy); g.lineTo(W - 44, cy); g.stroke();
  g.fillStyle = C.red; roundRect(g, cx + off - 6, cy - 14, 12, 28, 3); g.fill();
  const traitors = new Set(v.traitors || []), bribeNow = new Set(v.bribe_now || []);
  v.teams.forEach((ids, t) => {
    const step = Math.min(50, (cx - 80 - v.win_at * notch - 20) / Math.max(1, ids.length - 1));
    ids.forEach((id, i) => {
      const a = R[id] || UNKNOWN, alive = v.alive ? v.alive[id] !== false : true;
      const px = (t === 0 ? cx - 78 - i * step : cx + 78 + i * step) + off;
      const py = alive ? cy - 18 : cy + 120;
      block(g, a, px, py, 26, { dead: !alive, glow: bribeNow.has(id) || traitors.has(id) ? C.gold : (i === 0 ? teamCol[t] : null) });
      if (i === 0) txt(g, "CAPTAIN", px, py + 42, { font: font(9, true), color: teamCol[t], align: "center" });
      if (!alive) return;
      const s = v.strength[id] ?? 0, bw = 32;
      g.fillStyle = "#282837"; g.fillRect(px - bw / 2, py - 36, bw, 5);
      g.fillStyle = teamCol[t]; g.fillRect(px - bw / 2, py - 36, bw * s / v.strength_max, 5);
      if (v.last && v.last[id] != null) txt(g, v.last[id], px, py - 52, { font: font(11, true), color: bribeNow.has(id) ? C.gold : C.text, align: "center" });
      if (traitors.has(id)) txt(g, "$", px + 16, py - 10, { font: font(16, true), color: C.gold });
    });
  });
  if (v.totals) {
    txt(g, v.totals[0], cx - 140, 150, { font: font(34, true), color: teamCol[0], align: "center" });
    txt(g, "vs", cx, 146, { font: font(16), color: C.dim, align: "center" });
    txt(g, v.totals[1], cx + 140, 150, { font: font(34, true), color: teamCol[1], align: "center" });
  }
  txt(g, `pull ${v.pull}/${v.max_pulls}`, cx, 88, { font: font(14, true), color: C.text, align: "center" });
  txt(g, "number = strength committed last pull · bar = strength left · $ = took a bribe (spectators only)", cx, H - 22, { font: font(11), color: C.dim, align: "center" });
}

// ------------------------------------------------------------------ THE TOWER
function drawTower(g, v, R) {
  const A = animFor("tower"); A.fall = A.fall || {};
  const cx = W / 2, top = 230, tw = 560;
  gridLines(g, 20, 40, W - 40, H - 80, 20);
  g.fillStyle = "#3c3c50"; g.fillRect(cx - tw / 2, top, tw, 14);
  g.fillStyle = "#23232f"; g.fillRect(cx - 55, top + 14, 110, 250);
  g.strokeStyle = "#373746"; for (let y = top + 34; y < top + 264; y += 28) { g.beginPath(); g.moveTo(cx - 55, y); g.lineTo(cx + 55, y); g.stroke(); }
  const onTop = v.finalists.filter(id => (v.alive || {})[id] !== false || id === v.winner);
  const gap = tw / (onTop.length + 1);
  onTop.forEach((id, i) => {
    const a = R[id] || UNKNOWN, px = cx - tw / 2 + gap * (i + 1);
    block(g, a, px, top - 24, 36, { glow: id === v.winner ? C.gold : (id === v.speaker ? C.text : null) });
    if (id === v.winner) txt(g, "♛", px, top - 52, { font: font(26), color: C.gold, align: "center" });
    const votes = (v.tally || {})[id] || 0;
    if (votes) {
      g.fillStyle = C.red; g.fillRect(px - 18, top - 62 - votes * 11, 36, votes * 11);
      txt(g, votes, px, top - 70 - votes * 11, { font: font(13, true), color: C.red, align: "center" });
    }
    const jv = (v.jury_tally || {})[id];
    if (jv) txt(g, `jury ${jv}`, px, top - 84, { font: font(13, true), color: C.gold, align: "center" });
  });
  (v.falling || []).forEach((id, i) => {
    A.fall[id] = Math.min(1, (A.fall[id] ?? 0) + .012);
    if (A.fall[id] < 1) block(g, R[id] || UNKNOWN, cx + (i % 2 ? 230 : -230), top - 24 + A.fall[id] * 260, 30, { dead: true, label: false, alpha: 1 - A.fall[id] * .5 });
  });
  const jy = H - 110;
  g.fillStyle = "#1e1e2a"; roundRect(g, 40, jy - 30, W - 80, 96, 8); g.fill();
  g.strokeStyle = C.edge; g.lineWidth = 2; roundRect(g, 40, jy - 30, W - 80, 96, 8); g.stroke();
  txt(g, `JURY (${(v.jury || []).length})`, 56, jy - 10, { font: font(13, true), color: C.gold });
  const jury = (v.jury || []).filter(id => (A.fall[id] ?? 1) >= 1);
  const jg = (W - 140) / Math.max(1, jury.length);
  jury.forEach((id, i) => block(g, R[id] || UNKNOWN, 90 + jg * i + jg / 2 - 20, jy + 22, 24, {}));
  if (v.speaker && R[v.speaker]) txt(g, `speaking: ${R[v.speaker].short} ${R[v.speaker].name}`, cx, 90, { font: font(14), color: C.text, align: "center" });
  txt(g, `round ${v.round}`, cx, 64, { font: font(12), color: C.dim, align: "center" });
}

// ------------------------------------------------------------------ RESULTS
function drawResults(g, v, R) {
  const A = animFor("results"); A.t = (A.t || 0) + 1;
  gridLines(g, 20, 40, W - 40, H - 80, 20);
  const w = R[v.winner];
  if (w) {
    const r = 70 + 6 * Math.sin(A.t / 20);
    const grad = g.createRadialGradient(W / 2, 170, 10, W / 2, 170, r * 2);
    grad.addColorStop(0, "rgba(245,200,70,.35)"); grad.addColorStop(1, "rgba(245,200,70,0)");
    g.fillStyle = grad; g.fillRect(W / 2 - 200, 20, 400, 300);
    txt(g, "♛", W / 2, 110, { font: font(44), color: C.gold, align: "center" });
    block(g, w, W / 2, 170, 64, { glow: C.gold, label: false });
    txt(g, `${w.short} · ${w.name}`, W / 2, 238, { font: font(22, true), color: C.gold, align: "center" });
    txt(g, `wins ₩${(v.pot || 0).toLocaleString()}`, W / 2, 266, { font: font(16), color: C.text, align: "center" });
  } else {
    txt(g, "NO WINNER", W / 2, 170, { font: font(30, true), color: C.red, align: "center" });
    txt(g, "Not enough survivors to continue.", W / 2, 205, { font: font(14), color: C.dim, align: "center" });
  }
  txt(g, "FINAL STANDINGS", W / 2, 312, { font: font(14, true), color: C.pink, align: "center" });
  /* const list = v.standings || [], cols = 2, per = Math.ceil(list.length / cols);
  list.forEach((s, i) => {
    const a = R[s.id] || UNKNOWN, col = Math.floor(i / per), row = i % per;
    const x = W / 2 - 350 + col * 360, y = 344 + row * 34;
    txt(g, `${i + 1}.`, x, y + 5, { font: font(13, true), color: C.dim });
    block(g, a, x + 40, y, 20, { label: false, dead: s.status === "eliminated" });
    g.font = font(13, true);
    txt(g, clipText(g, `${a.short} ${a.name}`, 200), x + 60, y + 5, { font: font(13, true), color: C.text });
    const st = s.status === "winner" ? "WINNER" : s.status === "runner-up" ? "RUNNER-UP" : (s.eliminated_in ? `out · ${PHASE_SHORT[s.eliminated_in] || s.eliminated_in}` : "survived");
    txt(g, st, x + 340, y + 5, { font: font(11, s.status === "winner"), color: s.status === "winner" ? C.gold : C.dim, align: "right" });
  }); */

  const ABBR = { kindness: "KIN", foresight: "FOR", confidence: "CON", leadership: "LEA", trust: "TRU", friendly: "FRI", sarcasm: "SAR", openness: "OPE", pedantic: "PED" };
  const list = v.standings || [], cols = 2, per = Math.ceil(list.length / cols);
  list.forEach((s, i) => {
    const a = R[s.id] || UNKNOWN, col = Math.floor(i / per), row = i % per;
    const x = W / 2 - 390 + col * 400, y = 344 + row * 40;
    txt(g, `${i + 1}.`, x, y + 4, { font: font(13, true), color: C.dim });
    block(g, a, x + 36, y, 20, { label: false, dead: s.status === "eliminated" });
    g.font = font(13, true);
    txt(g, clipText(g, `${a.short} ${a.name}`, 185), x + 56, y + 2, { font: font(13, true), color: C.text });
    const initT = s.initial_traits || {}, finT = s.final_traits || {};
    const diffs = Object.keys(finT).filter(k => initT[k] != null && finT[k] !== initT[k]).map(k => `${ABBR[k] || k}:${initT[k]}→${finT[k]}`);
    const shiftStr = diffs.length ? `shifts: ${diffs.join(" ")}` : "traits unchanged";
    txt(g, clipText(g, shiftStr, 230), x + 56, y + 16, { font: font(10), color: diffs.length ? C.teal : C.dim });
    const st = s.status === "winner" ? "WINNER" : s.status === "runner-up" ? "RUNNER-UP" : (s.eliminated_in ? `out · ${PHASE_SHORT[s.eliminated_in] || s.eliminated_in}` : "survived");
    txt(g, st, x + 380, y + 4, { font: font(11, s.status === "winner"), color: s.status === "winner" ? C.gold : C.dim, align: "right" });
  });
}

const VIEWS = { setup: drawSetup, lobby: drawLobby, rlgl: drawRLGL, homeroom: drawHomeroom, tug: drawTug, tower: drawTower, results: drawResults };