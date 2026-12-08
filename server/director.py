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


def _is_finished(tdir: str) -> bool:
    try:
        with open(os.path.join(tdir, "state.json"), encoding="utf-8") as f:
            return json.load(f).get("next_phase", 0) >= len(PHASES)
    except (OSError, ValueError):
        return False


def _runs(root: str, base: str) -> list[str]:
    """Existing run folders for a base name: base, base-2, base-3, ... (oldest first)."""
    out = []
    if os.path.isdir(os.path.join(root, base)):
        out.append((1, base))
    if os.path.isdir(root):
        for d in os.listdir(root):
            if d.startswith(base + "-") and d[len(base) + 1:].isdigit():
                out.append((int(d[len(base) + 1:]), d))
    return [d for _, d in sorted(out)]


def resolve_run(root: str, base: str, mode: str) -> str:
    """Which tournament folder to use.
    new           -> a fresh folder: base if unused, else base-2, base-3, ... (never touches old runs)
    resume        -> the newest unfinished run of base (crash recovery); a fresh one if there is none
    replay        -> exactly the folder `base` (read-only viewing)
    replay-latest -> the newest run of base (read-only viewing)"""
    runs = _runs(root, base)
    if mode in ("replay", "replay-latest"):
        if mode == "replay" and os.path.isdir(os.path.join(root, base)):
            return base
        if not runs:
            raise SystemExit(f"Nothing to replay: no tournament named '{base}' in {root}/.")
        return runs[-1]
    if mode == "resume":
        for d in reversed(runs):     # unfinished = started (has a roster) but no winner yet
            if os.path.exists(os.path.join(root, d, "roster.json")) and not _is_finished(os.path.join(root, d)):
                return d
        print(f"[director] No unfinished '{base}' run to resume; starting a new one.")
    if not runs:
        return base
    n = 2
    while os.path.exists(os.path.join(root, f"{base}-{n}")):
        n += 1
    return f"{base}-{n}"


class SetupPlaceholder:
    """Stands in for a Director while the browser's Pre-Game Setup is open. Nothing is created on disk."""
    mode = "setup"
    name = ""
    finished = False
    tdir = None

    def __init__(self, args):
        self.args = args
        self.profiles = []
        self.ui = Spectators(None)
        self.hub = AgentHub([], args.deadline)
        self.ui.set_header(phase="setup", title="PRE-GAME SETUP", banner="Create your players in the browser",
                           sub="⚙ Setup → New Tournament: build up to 12 players, then press Start", can_restart=False)
        self.ui.set_view({"type": "setup"})

    async def run(self):
        return


class Director:
    def __init__(self, args, hub: AgentHub | None = None, ui: Spectators | None = None, profiles: list | None = None):
        self.args = args
        self.mode = getattr(args, "mode", "new")
        replay_latest = self.mode == "replay-latest"
        if replay_latest:
            self.mode = "replay"
        self.base = args.tournament
        self.name = resolve_run(args.tournaments_dir, self.base, "replay-latest" if replay_latest else self.mode)
        self.tdir = os.path.join(args.tournaments_dir, self.name)
        self.finished = False
        if profiles is not None and self.mode == "new":       # new round with the same agents
            self.profiles = roster_mod.freeze_profiles(self.tdir, profiles, source=f"new round of '{self.base}'")
        else:
            self.profiles = roster_mod.freeze_or_load(self.tdir, args.roster if self.mode != "replay" else None, args.players)
        print(f"[director] Tournament folder: {self.tdir} (mode: {self.mode})")
        self.records = Records(self.tdir, args.history_chars, readonly=self.mode == "replay")
        if ui is None:
            self.ui = Spectators(self.records)
        else:
            self.ui = ui
            ui.reset(self.records)
        self.agents = {p["id"]: AgentState(p) for p in self.profiles}     # created ONCE per tournament, never regenerated
        if hub is None:
            self.hub = AgentHub(self.profiles, args.deadline, on_change=self._on_connections)
        else:
            self.hub = hub
            hub.on_change = self._on_connections
        self.rng = random.Random(args.seed)
        self.ctx = Ctx(self.hub, self.ui, self.records, self.agents, args, self.rng)
        self.state_path = os.path.join(self.tdir, "state.json")
        self.next_phase = 0
        self.winner = None
        self._load_checkpoint()
        self.ui.set_phases(self._phase_list())
        self.ctx.push_roster()
        self.hub.welcome_extra = {"tournament": self.name, "phases": [t for _, t in PHASES]}
        self.ui.set_header(tournament=self.name, mode=self.mode, can_restart=False)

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
        if self.next_phase and self.mode != "replay":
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
        if self.mode == "replay":                       # read-only: show the saved tournament, never play
            self.finished = True
            last = ui.header.get("banner", "")
            ui.set_header(title=f"REPLAY · {self.name}", banner=last or "Saved tournament",
                          sub="Read-only. Use ▶ Replay below to watch it again.", can_restart=False)
            print(f"[director] Replay mode: showing '{self.name}'. No agents needed.")
            return
        ui.set_header(phase="lobby", title="LOBBY", banner="Waiting for agents to connect",
                      sub=f"Tournament '{self.name}' · {len(self.profiles)} agents")
        self._on_connections()
        if self.next_phase >= len(PHASES):
            print(f"[director] '{self.name}' is already finished. Start a new round with the ↻ button in the UI.")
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
                sh = lambda ids: ", ".join(self.agents[m].short for m in ids)
                splits = tug.split_alliances(teams, ctx.groups)
                note = ("Teams were formed from homeroom groups, keeping allies together where the numbers allowed: " + "; ".join(
                    f"{g['id']} ({sh([m for m in g['members'] if m in self.agents])})" for g in ctx.groups.values())
                    if ctx.groups else "No homeroom groups formed, so teams were drawn at random.")
                ctx.alliances.set_teams(teams, tug.TEAM_NAMES, splits)        # Alliances tab
                if splits:
                    note += " SPLIT ACROSS THE ROPE (these former allies are opponents in this match): " + "; ".join(
                        f"{gid}: {sh(s0)} on {tug.TEAM_NAMES[0]} vs {sh(s1)} on {tug.TEAM_NAMES[1]}" for gid, s0, s1 in splits)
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
        self.finished = True
        ui.set_header(phase="results", title="RESULTS", banner=text, sub=f"Tournament '{self.name}'", can_restart=True)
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
              f"[director] Click '↻ New tournament' in the UI to play another round with the same agents, "
              f"or press Ctrl+C to stop the server.")

    def new_round(self) -> "Director":
        """A fresh tournament with the SAME agents (starting personalities, no memory), reusing the
        connected agent processes and the open browsers."""
        import copy
        a = copy.copy(self.args)
        a.mode, a.tournament, a.roster = "new", self.base, None
        return Director(a, hub=self.hub, ui=self.ui, profiles=self.profiles)
