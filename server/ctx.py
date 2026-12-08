"""Shared context handed to every phase: the agents (same objects all tournament),
how to ask an agent for a decision, the spectator UI, records and settings."""
from __future__ import annotations

import asyncio
import random

from .hub import AgentHub, Spectators
from .records import Records
from .traits import describe, short as traits_short

CONFESSIONAL = "confessional"

BASE_SYSTEM = (
    "You are {name} (player {short}), a player in a turn-based strategy game show played between AI agents. "
    "The show has several phases: Red Light Green Light, a Homeroom where players mingle and form groups, "
    "Tug of War, a second Homeroom, and a final Tower vote. Players who are eliminated leave the competition "
    "(they may return as jurors in the final). Your goal is to stay in and win the prize. "
    "Doing nothing is not safe: in most rounds, stalling also gets you eliminated.\n\n"
    "YOUR CURRENT PERSONALITY & COMMUNICATION STYLE (let it visibily shape every decision and message):\n"
    "{personality}\n\n"
    "Like in any strategy board game, you may bluff and make or break alliances, as far as your personality allows. "
    "Keep any message you write to other players short (under 40 words). "
    "Always respond by calling the provided tool. In the `confessional` field, say one or two short in-character "
    "lines to the show's confession camera about your move, the way a reality-TV contestant would. "
    "Other players never see the confessional."
)

HISTORY_INTRO = (
    "\n\nRECORD OF EARLIER PHASES IN THIS TOURNAMENT (every player has read it; players are identified by number). "
    "It shows, turn by turn, what each player actually did. Use it to decide whom to trust, team up with, avoid "
    "or target, to spot who keeps their word and who doesn't, and let it colour how you talk to each player:\n"
)

# REVEAL_NOTE = ("\n- POST-PHASE REVEAL: when this phase ends, a turn-by-turn record of everyone's actions, INCLUDING "
#                "secret ones (individual choices, team chat, bribes, private chats, DMs and who voted for whom), is "
#                "published to all players and read before later phases. Your reputation follows you.")


class AgentState:
    """One agent for the whole tournament. Created once from the frozen roster; never regenerated."""

    def __init__(self, profile: dict):
        self.profile = profile
        self.id = profile["id"]
        self.number = profile["number"]
        self.short = profile["short"]
        self.nickname = profile["name"]
        self.name = f"Player {self.short} ({self.nickname})"
        self.color = profile["color"]
        self.icon = profile.get("icon", "smiley")
        self.traits = dict(profile["traits"])
        self.initial_traits = dict(profile["traits"])
        self.personality = describe(self.traits)
        self.alive = True
        self.status = "alive"            # alive | eliminated | winner
        self.eliminated_in = None        # phase title
        self.notes: list[str] = []       # private memory (DMs, bribe offers...)
        self.marks: dict = {}            # homeroom private marks (persist across homerooms)
        self.mingle_log: list = []       # homeroom conversations (persist)
        self.last_confessional = ""

    @property
    def label(self) -> str:
        return f"{self.short} {self.nickname}"

    def to_public(self) -> dict:
        return {"id": self.id, "number": self.number, "short": self.short, "name": self.nickname,
                "color": self.color, "icon": self.icon, "traits": self.traits, "status": self.status,
                "alive": self.alive, "eliminated_in": self.eliminated_in}

    def to_state(self) -> dict:
        return {"alive": self.alive, "status": self.status, "eliminated_in": self.eliminated_in,
                "notes": self.notes, "marks": self.marks, "mingle_log": self.mingle_log}

    def load_state(self, d: dict):
        for k in ("alive", "status", "eliminated_in", "traits", "initial_traits", "notes", "marks", "mingle_log"):
            if k in d:
                setattr(self, k, d[k])


class Ctx:
    def __init__(self, hub: AgentHub, ui: Spectators, records: Records, agents: dict[str, AgentState],
                 args, rng: random.Random):
        self.hub, self.ui, self.records, self.agents, self.args, self.rng = hub, ui, records, agents, args, rng
        self.reveal = not args.hide_secrets
        self.groups: dict = {}          # homeroom groups, persist between homerooms
        self.pot = 0
        self.phase_title = ""
        self.alliances = AllianceTracker(self)

    # ------------------------------------------------------------------ helpers
    def alive(self) -> list[AgentState]:
        return [a for a in self.agents.values() if a.alive]

    def by_number(self, n) -> AgentState | None:
        try:
            n = int(n)
        except (TypeError, ValueError):
            return None
        return next((a for a in self.agents.values() if a.number == n), None)

    async def wait(self, seconds: float):
        await asyncio.sleep(seconds / max(0.05, self.args.speed))

    def eliminate(self, a: AgentState):
        if a.alive:
            a.alive = False
            a.status = "eliminated"
            a.eliminated_in = self.phase_title
            self.pot += 100_000_000
            self.ui.set_header(pot=self.pot)
            self.push_roster()

    def push_roster(self):
        self.ui.set_roster([a.to_public() for a in self.agents.values()])

    def system_prompt(self, a: AgentState, rules: str) -> str:
        text = BASE_SYSTEM.format(name=a.name, short=a.short, personality=describe(a.traits))
        hist = self.records.history_text(a.id)
        if hist:
            text += HISTORY_INTRO + hist
        text += "\n\nRULES OF THE CURRENT PHASE:\n" + rules
        # if self.reveal:
        #     text += REVEAL_NOTE
        return text

    # ------------------------------------------------------------------ the one way to ask an agent
    async def ask(self, a: AgentState, rules: str, prompt: str, tool: str, schema: dict, default: dict,
                  mock: dict | None = None, kind: str = "", system: str | None = None) -> dict:
        """Ask agent `a` to call `tool`. Returns the tool input (with 'reasoning' = confessional),
        or `default` if the agent fails, times out or answers with something unusable."""
        schema = dict(schema)
        props = dict(schema.get("properties", {}))
        props.setdefault(CONFESSIONAL, {"type": "string",
                                        "description": "One or two short in-character lines to the confession camera about this move."})
        schema["properties"] = props
        schema["required"] = list(dict.fromkeys(schema.get("required", []) + [CONFESSIONAL]))
        if a.notes:
            prompt += "\n\nYOUR PRIVATE NOTES (only you know these):\n" + "\n".join(a.notes[-12:])
        payload = {
            "phase": self.phase_title, "kind": kind or tool,
            "system": system or self.system_prompt(a, rules),
            "prompt": prompt,
            "tool": {"name": tool, "description": "Submit your action for this step.", "input_schema": schema},
            "mock": {**(mock if mock is not None else default), CONFESSIONAL: _mock_line(self.rng)},
        }
        resp = await self.hub.ask(a.id, payload)
        out, problem = None, None
        if resp is None:
            problem = "no answer (timed out or disconnected)"
        elif resp.get("error"):
            problem = resp["error"]
        else:
            got = resp.get("input")
            missing = [k for k in schema["required"] if not isinstance(got, dict) or k not in got]
            if missing:
                problem = f"unusable answer (missing {missing})"
            else:
                out = dict(got)
        if out is None:
            self.ui.event("system", f"Agent problem ({a.short}, {tool}): {problem}. Using default action.", color="#eb3c3c")
            out = dict(default)
            out[CONFESSIONAL] = f"(no answer: {problem})"
        out["reasoning"] = str(out.pop(CONFESSIONAL, "")).strip()
        a.last_confessional = out["reasoning"]
        return out

    async def ask_many(self, agents, fn):
        """Run fn(agent) for every agent at once (simultaneous secret moves). Returns {agent: result}."""
        agents = list(agents)
        results = await asyncio.gather(*(fn(a) for a in agents))
        return dict(zip(agents, results))

    def confess(self, a: AgentState, tag: str, out: dict):
        self.ui.event("reason", f"{tag} {out.get('reasoning', '')}".strip()[:360], who=a, private=True)


_MOCK_LINES = ["Nobody saw that coming. Including me.", "I play the long game.", "Trust? Never heard of it.",
               "Just vibes and probability.", "I'm here to make friends. Mostly.", "Stay calm, look harmless."]


def _mock_line(rng) -> str:
    return rng.choice(_MOCK_LINES)


def clamp_int(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def traits_line(a: AgentState) -> str:
    return traits_short(a.traits)


class AllianceTracker:
    """Keeps the story of every alliance for the spectator UI's Alliances tab.

    The homeroom code only knows the groups as they are *now*; the tracker compares each new
    snapshot with the previous one to record who formed, joined, left or was eliminated, and when.
    It also keeps the agents' private ally/enemy marks and the Tug of War teams (spectators only)."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.groups: dict = {}            # gid -> {id, members, former, status, formed, events}
        self.events: list[dict] = []      # chronological, for the timeline
        self.marks: dict = {}             # agent id -> {target id: stance}
        self.teams: dict | None = None    # Tug of War teams + split alliances
        self._last: dict = {}             # gid -> set(members), previous snapshot

    def _when(self, rnd=None) -> dict:
        return {"phase": self.ctx.phase_title, "round": rnd}

    def _log(self, gid, kind, who, text, rnd=None):
        e = {"gid": gid, "kind": kind, "who": list(who), "text": text, **self._when(rnd)}
        self.events.append(e)
        if gid in self.groups:
            self.groups[gid]["events"].append(e)

    def update_groups(self, groups: dict, rnd=None):
        """Call with the homeroom's current groups ({gid: {"members": [...]}}) whenever they may have changed."""
        alive = {a.id for a in self.ctx.alive()}
        now = {gid: set(g.get("members", [])) for gid, g in (groups or {}).items()}
        for gid, members in now.items():
            old = self._last.get(gid)
            if gid not in self.groups:
                self.groups[gid] = {"id": gid, "members": [], "former": [], "status": "active",
                                    "formed": self._when(rnd), "events": []}
            g = self.groups[gid]
            if old is None:
                g["status"], g["formed"] = "active", self._when(rnd)
                self._log(gid, "formed", sorted(members), f"{gid} formed", rnd)
            else:
                for m in sorted(members - old):
                    self._log(gid, "joined", [m], f"joined {gid}", rnd)
                for m in sorted(old - members):
                    kind = "eliminated" if m not in alive else "left"
                    self._log(gid, kind, [m], f"{'eliminated from' if kind == 'eliminated' else 'left'} {gid}", rnd)
            g["members"] = sorted(members)
            g["former"] = sorted(set(g["former"]) | (old or set()) - members)
        for gid, old in self._last.items():
            if gid not in now and gid in self.groups and self.groups[gid]["status"] == "active":
                self.groups[gid]["status"] = "dissolved"
                self.groups[gid]["former"] = sorted(set(self.groups[gid]["former"]) | old)
                self.groups[gid]["members"] = []
                self._log(gid, "dissolved", sorted(old), f"{gid} dissolved", rnd)
        self._last = now
        self.publish()

    def update_marks(self, agent_marks: dict):
        """agent id -> {target id: {"stance": ...}} (the agents' private marks)."""
        self.marks = {aid: {t: (m.get("stance") if isinstance(m, dict) else m) for t, m in (ms or {}).items()}
                      for aid, ms in agent_marks.items()}
        self.publish()

    def set_teams(self, teams: list, names, splits: list):
        self.teams = {"names": list(names), "sides": [[a.id for a in t] for t in teams],
                      "splits": [{"gid": gid, "sides": [s0, s1]} for gid, s0, s1 in splits],
                      "phase": self.ctx.phase_title}
        for gid, s0, s1 in splits:
            self._log(gid, "split", s0 + s1, f"{gid} split across the rope", None)
        self.publish()

    def payload(self) -> dict:
        return {"groups": list(self.groups.values()), "events": self.events[-200:], "marks": self.marks,
                "teams": self.teams}

    def publish(self):
        if hasattr(self.ctx.ui, "set_alliances"):
            self.ctx.ui.set_alliances(self.payload())
