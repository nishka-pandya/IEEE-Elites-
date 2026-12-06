"""Tournament director: LOBBY → RLGL → HOMEROOM 1 → TUG OF WAR → HOMEROOM 2 → TOWER → RESULTS.

The same AgentState objects (built once from the frozen roster) go through every
phase. After each phase: the turn-by-turn record is appended to history.txt and
a checkpoint (state.json) is written, so a crashed server resumes at the next phase.
"""
from __future__ import annotations

import asyncio
import json
import os
import random

from . import roster as roster_mod
from .ctx import AgentState, Ctx
from .games import homeroom, rlgl, tower, tug
from .hub import AgentHub, Spectators
from .records import Records
from .traits import short as traits_short

PHASES = [
    ("rlgl", "Red Light, Green Light"),
    ("homeroom1", "Homeroom 1"),
    ("tug", "Tug of War"),
    ("homeroom2", "Homeroom 2"),
    ("tower", "The Tower"),
]


class Director:
    def __init__(self, args):
        self.args = args
        self.tdir = os.path.join(args.tournaments_dir, args.tournament)
        self.profiles = roster_mod.freeze_or_load(self.tdir, args.roster, args.players)
        self.records = Records(self.tdir, args.history_chars)
        self.ui = Spectators(self.records)
        self.agents = {p["id"]: AgentState(p) for p in self.profiles}     # created ONCE, never regenerated
        self.hub = AgentHub(self.profiles, args.deadline, on_change=self._on_connections)
        self.rng = random.Random(args.seed)
        self.ctx = Ctx(self.hub, self.ui, self.records, self.agents, args, self.rng)
        self.state_path = os.path.join(self.tdir, "state.json")
        self.next_phase = 0
        self.winner = None
        self._load_checkpoint()
        self.ui.set_phases(self._phase_list())
        self.ctx.push_roster()
        self.hub.welcome_extra = {"tournament": args.tournament, "phases": [t for _, t in PHASES]}

    # ------------------------------------------------------------------ checkpoints
    def _load_checkpoint(self):
        if not os.path.exists(self.state_path):
            return
        with open(self.state_path, encoding="utf-8") as f:
            st = json.load(f)
        self.next_phase = st.get("next_phase", 0)
        self.ctx.groups = st.get("groups", {})
        self.ctx.pot = st.get("pot", 0)
        self.winner = st.get("winner")
        for aid, d in st.get("agents", {}).items():
            if aid in self.agents:
                self.agents[aid].load_state(d)
        self.ui.set_header(pot=self.ctx.pot)
        if self.next_phase:
            print(f"[director] Resuming tournament '{self.args.tournament}' at phase {self.next_phase + 1}"
                  f" ({PHASES[self.next_phase][1] if self.next_phase < len(PHASES) else 'results'}).")

    def _save_checkpoint(self):
        st = {"next_phase": self.next_phase, "groups": self.ctx.groups, "pot": self.ctx.pot, "winner": self.winner,
              "agents": {aid: a.to_state() for aid, a in self.agents.items()}}
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1, default=str)
        os.replace(tmp, self.state_path)

    # ------------------------------------------------------------------ UI helpers
    def _phase_list(self, current: int | None = None):
        out = []
        for i, (slug, title) in enumerate(PHASES):
            status = "done" if i < self.next_phase else ("live" if i == current else "next")
            out.append({"slug": slug, "title": title, "status": status})
        return out

    def _on_connections(self):
        connected = set(self.hub.connected())
        roster = [{**a.to_public(), "connected": a.id in connected} for a in self.agents.values()]
        self.ui.set_roster(roster)
        if self.ui.view.get("type") == "lobby":
            self.ui.set_view({"type": "lobby", "connected": sorted(connected), "expected": [p["id"] for p in self.profiles]})

    # ------------------------------------------------------------------ main loop
    async def run(self):
        ui, ctx = self.ui, self.ctx
        ui.set_header(phase="lobby", title="LOBBY", banner="Waiting for agents to connect",
                      sub=f"Tournament '{self.args.tournament}' · {len(self.profiles)} agents")
        self._on_connections()
        if self.next_phase >= len(PHASES):
            print("[director] This tournament is already finished. Use a new --tournament name to play again.")
            await self._finish(already=True)
            return
        await self.hub.wait_for_all([p["id"] for p in self.profiles],
                                    report=lambda m: print(f"[lobby] waiting for {len(m)} agent(s): {', '.join(m)}"))
        print("[lobby] All agents connected.")
        ui.event("system", f"All {len(self.profiles)} agents connected. The tournament begins.")
        for a in self.agents.values():
            a.initial_traits = dict(a.traits)
            ui.event("system", f"{a.name}: {traits_short(a.traits)}", private=True)
        await ctx.wait(self.args.start_delay)

        while self.next_phase < len(PHASES):
            slug, title = PHASES[self.next_phase]
            roster_mod.verify(self.tdir, self.profiles)            # personalities must not have changed
            players = ctx.alive()
            if len(players) < 2:
                ui.event("system", f"Only {len(players)} player(s) left before {title}: the tournament ends here.", color="#f5c846")
                break
            ctx.phase_title = title
            ui.set_phases(self._phase_list(self.next_phase))
            ui.set_header(phase=slug, title=title.upper(), banner=title, sub=f"{len(players)} players")
            await self.hub.broadcast({"type": "phase", "slug": slug, "title": title})
            before = {a.id for a in players}
            print(f"\n=== PHASE {self.next_phase + 1}: {title} ({len(players)} players) ===")

            if slug == "rlgl":
                lines = await rlgl.play(ctx, players, slots=self.args.slots or len(players))
            elif slug.startswith("homeroom"):
                lines = await homeroom.play(ctx, players, title.upper(), rounds=self.args.homeroom_rounds)
            elif slug == "tug":
                teams = tug.build_teams(players, ctx.groups, self.rng)
                note = ("Teams were formed from homeroom groups: " + "; ".join(
                    f"{g['id']} ({', '.join(self.agents[m].short for m in g['members'] if m in self.agents)})"
                    for g in ctx.groups.values()) if ctx.groups else "No homeroom groups formed, so teams were drawn at random.")
                if not teams[0] or not teams[1]:
                    lines = ["Not enough players for two teams."]
                else:
                    lines = await tug.play(ctx, teams, note)
            elif slug == "tower":
                jury = [a for a in self.agents.values() if not a.alive]
                lines, w = await tower.play(ctx, players, jury)
                self.winner = w.id
            self.records.save_phase(slug, title, lines)
            for aid in before:
                a = self.agents[aid]
                if not a.alive:
                    await self.hub.send(aid, {"type": "status", "status": "eliminated",
                                              "text": f"You were eliminated in {title}. You stay connected: eliminated players form the jury in the Tower."})
            self.next_phase += 1
            self._save_checkpoint()
            ctx.push_roster()
            ui.set_phases(self._phase_list())
            ui.event("system", f"{title} complete. Record saved.")
            await ctx.wait(self.args.intermission)

        await self._finish()

    async def _finish(self, already=False):
        ui, ctx = self.ui, self.ctx
        alive = ctx.alive()
        if not self.winner and len(alive) == 1:
            self.winner = alive[0].id
            alive[0].status = "winner"
        w = self.agents.get(self.winner) if self.winner else None
        self.next_phase = max(self.next_phase, len(PHASES)) if (w or not alive) else self.next_phase
        if not already:
            self._save_checkpoint()
        text = f"{w.name} wins ₩{ctx.pot:,}!" if w else "No winner: not enough survivors."
        titles = [t for _, t in PHASES]

        def rank(a):   # winner, runner-up, still alive, then by how late they were eliminated
            late = titles.index(a.eliminated_in) if a.eliminated_in in titles else -1
            return (a.status != "winner", a.status != "runner-up", not a.alive, -late)
        order = sorted(self.agents.values(), key=rank)
        ui.set_phases(self._phase_list())
        ui.set_header(phase="results", title="RESULTS", banner=text, sub=f"Tournament '{self.args.tournament}'")
        ui.set_view({"type": "results", "winner": self.winner, "pot": ctx.pot,
                     "standings": [{
                         "id": a.id, 
                         "status": a.status, 
                         "eliminated_in": a.eliminated_in,
                         "initial_traits": getattr(a, "initial_traits", dict(a.traits)), 
                         "final_traits": dict(a.traits), 
                         } for a in order]})
        ctx.push_roster()
        ui.event("system", f"TOURNAMENT OVER. {text}", color="#f5c846")
        await self.hub.broadcast({"type": "game_over", "text": text})
        print(f"\n[director] TOURNAMENT OVER. {text}\n[director] Records: {self.tdir}\n"
              f"[director] The UI stays up; press Ctrl+C to stop the server.")
