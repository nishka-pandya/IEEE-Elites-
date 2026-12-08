/* Alliances tab: homeroom groups (with their history), Tug of War teams and the agents' private trust marks.
   Data comes from the server's AllianceTracker as {"type": "alliances"} messages (also replayed). */
"use strict";

function setAlliances(al) {
  S.alliances = al || {};
  const n = (S.alliances.groups || []).filter(g => g.status === "active").length;
  $("t-alliances").textContent = n ? `🤝 Alliances (${n})` : "🤝 Alliances";
  renderAlliances();
}

function alAgent(id) { return S.roster[id] || { id, short: "?", name: id, color: "#555566", icon: "smiley", alive: false }; }
function alMember(id, cls = "") {
  const a = alAgent(id), out = a.alive === false && !["winner", "runner-up"].includes(a.status);
  return `<span class="mem ${cls} ${out && !cls ? "out" : ""}" title="${esc(a.name)}${out ? " (eliminated)" : ""}">${faceImg(a, 22, out)}${esc(a.short)} ${esc(a.name)}</span>`;
}
function alWhen(w) {
  if (!w) return "";
  return `${esc(w.phase || "")}${w.round != null && w.round !== 0 ? ` · round ${w.round}` : w.round === 0 ? " · carried over" : ""}`;
}

function renderAlliances() {
  const body = $("al-body");
  if (!body || $("alliances").hidden) return;
  const al = S.alliances || {};
  const groups = (al.groups || []).slice().sort((a, b) => (a.status === b.status ? 0 : a.status === "active" ? -1 : 1));
  const marks = al.marks || {}, teams = al.teams, events = al.events || [];
  const active = groups.filter(g => g.status === "active");
  const allied = new Set(active.flatMap(g => g.members));
  const alive = S.rosterList.filter(a => a.alive);
  let mutual = 0, betray = 0;
  const pairs = new Set();
  Object.entries(marks).forEach(([a, ms]) => Object.entries(ms).forEach(([b, st]) => {
    const back = (marks[b] || {})[a], key = [a, b].sort().join("|");
    if (pairs.has(key)) return;
    if (st === "ally" && back === "ally") { mutual++; pairs.add(key); }
    else if ((st === "ally" && back === "enemy") || (st === "enemy" && back === "ally")) { betray++; pairs.add(key); }
  }));
  $("al-summary").innerHTML = [
    ["active groups", active.length], ["dissolved", groups.length - active.length],
    ["in a group", `${alive.filter(a => allied.has(a.id)).length}/${alive.length}`], ["solo", alive.filter(a => !allied.has(a.id)).length],
    ["mutual allies", mutual], ["one-sided trust", betray],
  ].map(([k, v]) => `<div class="al-stat"><b>${v}</b>${k}</div>`).join("");

  if (!groups.length && !teams && !Object.keys(marks).length) {
    body.innerHTML = `<div class="al-empty"><b>🤝</b>No alliances yet.<br>Groups form in the Homeroom: agents invite each other, accept or refuse,
      and privately mark who they see as an ally or an enemy. They will show up here as soon as it happens.</div>`;
    return;
  }

  let h = "";
  // ---- groups
  h += `<div class="al-h">GROUPS</div>`;
  h += groups.length ? `<div class="al-groups">` + groups.map((g, i) => {
    const col = groupColor(g.id, i);
    const split = teams && (teams.splits || []).find(s => s.gid === g.id);
    return `<div class="gcard ${g.status}" style="--gc:${col}">
      <div class="gh"><span class="gid">${esc(g.id)}</span><span>${split ? `<span class="tag split">SPLIT AT THE ROPE</span> ` : ""}<span class="tag ${g.status}">${g.status.toUpperCase()}</span></span></div>
      <div class="when">formed ${alWhen(g.formed)}</div>
      <div class="members">${g.members.length ? g.members.map(m => alMember(m)).join("") : `<span class="hint">no members left</span>`}</div>
      ${g.former && g.former.length ? `<div class="former-h">FORMER</div><div class="members">${g.former.map(m => alMember(m, "former")).join("")}</div>` : ""}
      ${(g.events || []).length ? `<ul class="tl">${g.events.slice().reverse().map(e => `<li><span class="k ${e.kind}">${e.kind}</span> ${e.who.map(w => esc(alAgent(w).short)).join(", ")} <span class="hint">· ${alWhen(e)}</span></li>`).join("")}</ul>` : ""}
    </div>`;
  }).join("") + `</div>` : `<p class="hint">No groups have formed yet.</p>`;

  // ---- tug of war teams
  if (teams && teams.sides) {
    const gOf = {};
    groups.forEach((g, i) => [...g.members, ...(g.former || [])].forEach(m => { if (!gOf[m]) gOf[m] = groupColor(g.id, i); }));
    const team = (t) => `<div class="team" style="--tc:${t ? "var(--pink)" : "var(--teal)"}"><h4>${esc((teams.names || [])[t] || `TEAM ${t + 1}`)}</h4>
      ${teams.sides[t].map(m => `<div>${alMember(m)}${gOf[m] ? `<span class="dotg" style="display:inline-block;background:${gOf[m]}" title="alliance"></span>` : ""}</div>`).join("")}</div>`;
    h += `<div class="al-h">TUG OF WAR TEAMS</div><div class="teams">${team(0)}<div class="rope">⟵ 🪢 ⟶</div>${team(1)}</div>`;
    h += `<div class="splits">${(teams.splits || []).length
      ? teams.splits.map(s => `<div>⚔ <b style="color:${groupColor(s.gid)}">${esc(s.gid)}</b> split: ${s.sides[0].map(m => esc(alAgent(m).short)).join(", ")} vs ${s.sides[1].map(m => esc(alAgent(m).short)).join(", ")}, now opponents on the rope</div>`).join("")
      : "No alliance had to be split; every group pulls on one side."}</div>`;
  }

  // ---- trust grid
  const ids = S.rosterList.map(a => a.id).filter(id => marks[id] || Object.values(marks).some(ms => ms[id]));
  if (ids.length) {
    h += `<div class="al-h">PRIVATE TRUST MARKS <span class="hint" style="letter-spacing:0">(row marks column · only that agent and spectators can see these)</span></div>`;
    h += `<table class="trust"><tr><th></th>${ids.map(id => `<th title="${esc(alAgent(id).name)}">${faceImg(alAgent(id), 22)}</th>`).join("")}</tr>` +
      ids.map(r => `<tr><td class="rowh">${faceImg(alAgent(r), 20)}${esc(alAgent(r).short)}</td>` + ids.map(c => {
        if (r === c) return `<td class="c self"></td>`;
        const st = (marks[r] || {})[c], back = (marks[c] || {})[r];
        const mu = st === "ally" && back === "ally";
        return `<td class="c ${st || "none"}${mu ? " mutual" : ""}" title="${esc(alAgent(r).short)} → ${esc(alAgent(c).short)}: ${st || "no mark"}${back ? ` (they say: ${back})` : ""}"></td>`;
      }).join("") + `</tr>`).join("") + `</table>`;
    h += `<div class="legend"><span><i style="background:rgba(60,220,120,.55)"></i>ally</span><span><i style="background:rgba(120,120,140,.35)"></i>neutral</span>
      <span><i style="background:rgba(235,60,60,.6)"></i>enemy</span><span><i style="background:#181822"></i>no mark</span><span><i style="box-shadow:inset 0 0 0 2px var(--gold)"></i>mutual allies</span></div>`;
  }

  // ---- timeline
  if (events.length) {
    h += `<div class="al-h">TIMELINE</div><ul class="timeline">` + events.slice().reverse().map(e =>
      `<li><span class="k ${e.kind}">${e.kind}</span><b style="color:${groupColor(e.gid)}">${esc(e.gid)}</b>
       <span class="members">${e.who.map(w => alMember(w)).join("")}</span><span class="w">${alWhen(e)}</span></li>`).join("") + `</ul>`;
  }
  body.innerHTML = h;
}
