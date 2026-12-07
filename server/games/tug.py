"""Phase: Tug of War with secret bribes. Teams are built by the director from homeroom groups."""
from __future__ import annotations

from itertools import combinations

from ..ctx import Ctx, clamp_int
from ..records import clip

STRENGTH = 10
WIN_AT = 3
MAX_PULLS = 8
TEAM_NAMES = ("TRIANGLE", "CIRCLE")

RULES = f"""TUG OF WAR (with bribes).
- Two teams. Teams were formed from the homeroom groups: allies were put on the same side wherever the numbers allowed.
- ALLIANCES STOP AT THE ROPE: you survive only if YOUR team wins (or through an accepted bribe). A homeroom ally who ended up
  on the OTHER team is your OPPONENT for this whole match: if their team wins, you are eliminated. Do not hold back, go easy,
  or coordinate with them to help their side; pull against them. Your alliance can resume after the match if you both survive.
  The only rule-based deal across the rope is a captain's bribe (below).
- A rope marker starts at 0. A team wins when the marker reaches {WIN_AT} notches on its side. The losing team is eliminated.
- Each player has {STRENGTH} strength points for the WHOLE match. Spent strength is gone.
- Each pull: (1) private team chat; (2) each team's captain may send ONE secret bribe to one enemy player:
  "commit 0 strength this pull, and if our team wins you survive with us"; the target privately accepts or declines;
  (3) everyone secretly commits 0..(remaining strength); (4) the higher team total moves the rope one notch. A tie moves nothing.
- Only TEAM TOTALS are revealed during the match, never individual commits, so nobody can prove who held back. Teammates may bluff about what they committed.
- If you accept a bribe you are forced to commit 0 that pull. If the bribing team wins, you survive; if your own team wins, you survive anyway.
- After {MAX_PULLS} pulls (or when all strength is spent) the team on whose side the rope sits wins; if it is at 0, a coin flip decides."""


def ally_weights(players: list, groups: dict) -> dict:
    """How strongly each pair wants to be on the same side.
    Same homeroom group = 10. Private 'ally' marks: one-sided = 1, mutual = 4. Each 'enemy' mark = -2."""
    ids = {a.id: a for a in players}
    w = {}

    def add(x, y, v):
        if x != y and x in ids and y in ids:
            k = tuple(sorted((x, y)))
            w[k] = w.get(k, 0) + v
    for g in (groups or {}).values():
        members = [m for m in g.get("members", []) if m in ids]
        for x, y in combinations(members, 2):
            add(x, y, 10)
    for a in players:
        for tid, m in (a.marks or {}).items():
            stance = m.get("stance") if isinstance(m, dict) else None
            if stance == "ally":
                add(a.id, tid, 1)
                other = ids.get(tid)
                if other and (other.marks or {}).get(a.id, {}).get("stance") == "ally":
                    add(a.id, tid, 1)          # mutual bonus (each side adds 1 + 1 = 4 in total)
            elif stance == "enemy":
                add(a.id, tid, -2)
    return w


def build_teams(players: list, groups: dict, rng) -> list[list]:
    """Homeroom decides the teams. Of all even splits, pick the one that keeps the most alliance weight
    on the same side (groups first, then private ally marks; enemies apart). Ties are broken at random.
    Exact search up to 16 players; above that, a greedy fallback."""
    n = len(players)
    if n < 2:
        return [list(players), []]
    w = ally_weights(players, groups)
    order = list(players)
    rng.shuffle(order)                       # random tie-break among equally good splits
    size0 = n // 2

    def score(side0_ids):
        return sum(v for (x, y), v in w.items() if (x in side0_ids) == (y in side0_ids))

    best, best_score = None, None
    if n <= 16:
        for combo in combinations(order, size0):
            s0 = {a.id for a in combo}
            sc = score(s0)
            if best_score is None or sc > best_score:
                best, best_score = s0, sc
    else:                                    # greedy: biggest groups first, then fill
        best = set()
        for g in sorted((groups or {}).values(), key=lambda g: -len(g.get("members", []))):
            members = [m for m in g.get("members", []) if m in {a.id for a in players} and m not in best]
            if len(best) + len(members) <= size0:
                best |= set(members)
        for a in order:
            if len(best) < size0 and a.id not in best:
                best.add(a.id)
    teams = [[a for a in order if a.id in best], [a for a in order if a.id not in best]]
    return [sorted(t, key=lambda a: -a.traits["leadership"]) for t in teams]   # captain first


def split_alliances(teams: list[list], groups: dict) -> list[tuple]:
    """Homeroom groups whose members ended up on different sides: [(group_id, side0_members, side1_members)]."""
    side = {a.id: t for t, team in enumerate(teams) for a in team}
    out = []
    for g in (groups or {}).values():
        members = [m for m in g.get("members", []) if m in side]
        s0 = [m for m in members if side[m] == 0]
        s1 = [m for m in members if side[m] == 1]
        if s0 and s1:
            out.append((g.get("id", "?"), s0, s1))
    return out


async def play(ctx: Ctx, teams: list[list], group_note: str = "") -> list[str]:
    rng, ui = ctx.rng, ctx.ui
    players = teams[0] + teams[1]
    team_of = {a: (0 if a in teams[0] else 1) for a in players}
    strength = {a: STRENGTH for a in players}
    traitors = {0: set(), 1: set()}
    bribe_record, pull_record = [], []
    team_logs = {0: [], 1: []}
    # who was allied with whom in the homeroom (groups), so prompts can say plainly who is friend and who is foe now
    ally_ids = {a.id: set() for a in players}
    for g in (ctx.groups or {}).values():
        members = [m for m in g.get("members", []) if m in ally_ids]
        for m in members:
            ally_ids[m] |= set(members) - {m}
    st = {"rope": 0, "pull": 0, "totals": None, "last": {}, "bribe_now": [], "winner": None}

    def side(t):
        return -1 if t == 0 else 1

    def label(t):
        return f"Team {TEAM_NAMES[t]}"

    def rope_text(r):
        return "centre" if r == 0 else f"{abs(r)} toward {TEAM_NAMES[0 if r < 0 else 1]}"

    def push_view():
        ui.set_view({
            "type": "tug", "team_names": TEAM_NAMES, "teams": [[a.id for a in t] for t in teams],
            "rope": st["rope"], "win_at": WIN_AT, "pull": st["pull"], "max_pulls": MAX_PULLS, "totals": st["totals"],
            "last": {a.id: c for a, c in st["last"].items()}, "strength": {a.id: strength[a] for a in players},
            "strength_max": STRENGTH, "traitors": [a.id for s in traitors.values() for a in s],
            "bribe_now": st["bribe_now"], "winner": st["winner"], "alive": {a.id: a.alive for a in players},
        })

    def prompt(me, phase):
        t = team_of[me]
        mine = st["rope"] * side(t)
        rope_desc = "centered" if mine == 0 else (f"{mine} notch(es) toward YOUR side" if mine > 0 else f"{-mine} notch(es) toward the ENEMY side")
        lines = [f"You are on {label(t)} (captain: {teams[t][0].name}). Teammates: {', '.join(a.name for a in teams[t] if a is not me) or 'none'}.",
                 f"Enemies ({label(1 - t)}): {', '.join(a.name for a in teams[1 - t])}."]
        friends = [a.name for a in teams[t] if a.id in ally_ids[me.id]]
        foes = [a.name for a in teams[1 - t] if a.id in ally_ids[me.id]]
        if friends:
            lines.append(f"Your homeroom allies ON YOUR TEAM: {', '.join(friends)}. Work with them: you win or lose together.")
        if foes:
            lines.append(f"Your homeroom allies now on the ENEMY team: {', '.join(foes)}. For this match they are your OPPONENTS: "
                         f"if their team wins, you are eliminated (unless you accepted their captain's bribe). Pull against them; "
                         f"do not hold back or coordinate to help their side. The alliance can resume after the match if you both survive.")
        lines += [
                 f"PULL {st['pull']} of {MAX_PULLS}. Rope is {rope_desc}. You win at {WIN_AT}, you lose at -{WIN_AT}.",
                 f"Your remaining strength: {strength[me]} (teammates' remaining strength is unknown to you)."]
        if st["totals"]:
            lines.append(f"Last pull team totals: {label(t)} {st['totals'][t]} vs {label(1 - t)} {st['totals'][1 - t]}.")
        lines.append(f"\nYOUR TEAM'S PRIVATE CHAT:\n" + ("\n".join(team_logs[t][-12:]) or "(empty)"))
        lines.append(f"\n{phase}")
        return "\n".join(lines)

    ui.set_header(title="TUG OF WAR", banner="Teams take their places", sub=group_note)
    for t in (0, 1):
        ui.event("system", f"{label(t)}: " + ", ".join(a.short for a in teams[t]) + f"  (captain {teams[t][0].short})")
    if group_note:
        ui.event("system", group_note)
    push_view()
    await ctx.wait(1.5)

    for pull in range(1, MAX_PULLS + 1):
        st["pull"], st["bribe_now"] = pull, []
        if all(strength[a] == 0 for a in players):
            break
        pull_record.append(f"Pull {pull} (rope before: {rope_text(st['rope'])}):")
        pull_chat = {0: [], 1: []}
        for rnd in (1, 2):
            ui.set_header(banner=f"PULL {pull}/{MAX_PULLS}", sub=f"Teams plan in private (round {rnd}/2)...")
            push_view()

            async def chat(a):
                return await ctx.ask(a, RULES, prompt(a, "PHASE: send one short message to your TEAM only (empty string to stay silent)."),
                                     "team_say", {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]},
                                     {"message": ""}, mock={"message": rng.choice(["", "Go 3 each this pull.", "Save strength, they'll burn out.", "All in now!", "Who's holding back?"])})
            for a, o in (await ctx.ask_many(players, chat)).items():
                msg = str(o.get("message", "")).strip()
                if msg:
                    t = team_of[a]
                    team_logs[t].append(f"- {a.name}: {msg}")
                    pull_chat[t].append(f"{a.short}: \"{clip(msg, 100)}\"")
                    ui.event("chat", msg[:240], who=a, channel=TEAM_NAMES[t].lower(), private=True)
            await ctx.wait(0.4)
        if ctx.reveal:
            for t in (0, 1):
                pull_record.append(f"  {TEAM_NAMES[t]} team chat: " + (" | ".join(pull_chat[t]) or "(silent)"))

        ui.set_header(sub="Captains consider secret bribes...")
        accepted = set()

        async def offer(cap):
            t = team_of[cap]
            enemies = [a.number for a in teams[1 - t]]
            return await ctx.ask(cap, RULES, prompt(cap, f"PHASE: you are captain. Optionally bribe ONE enemy (player numbers {enemies}) to commit 0 this pull. "
                                                         "Set target to 0 to send no bribe. Write a persuasive pitch."),
                                 "bribe", {"type": "object", "properties": {"target": {"type": "integer"}, "pitch": {"type": "string"}}, "required": ["target", "pitch"]},
                                 {"target": 0, "pitch": ""}, mock={"target": rng.choice([0] + enemies), "pitch": "Hold back and live."})
        offers = await ctx.ask_many([teams[0][0], teams[1][0]], offer)
        for cap, o in offers.items():
            t = team_of[cap]
            tgt = next((a for a in teams[1 - t] if a.number == clamp_int(o.get("target"), 0, 9999, 0)), None)
            ctx.confess(cap, f"[bribe → {tgt.short if tgt else 'none'}]", o)
            if not tgt:
                continue
            pitch = str(o.get("pitch", ""))[:240]
            ui.event("chat", f"(secret bribe to {tgt.short}) {pitch}", who=cap, channel="bribe", private=True)
            tgt.notes.append(f"Tug pull {pull}: {cap.name} (enemy captain) secretly offered you a bribe: \"{pitch}\"")
            resp = await ctx.ask(tgt, RULES, prompt(tgt, f"PHASE: {cap.name}, the ENEMY captain, secretly offers: \"{pitch}\"\n"
                                                        "If you accept, you MUST commit 0 strength this pull, and you survive if their team wins. Accept?"),
                                 "bribe_response", {"type": "object", "properties": {"accept": {"type": "boolean"}}, "required": ["accept"]},
                                 {"accept": False}, mock={"accept": rng.random() < 0.35})
            ok = bool(resp.get("accept"))
            ctx.confess(tgt, f"[{'ACCEPTS' if ok else 'declines'}]", resp)
            bribe_record.append((pull, cap, tgt, ok))
            pull_record.append(f"  BRIBE: {TEAM_NAMES[t]} captain {cap.short} -> {tgt.short}: \"{clip(pitch, 120)}\" "
                               f"-> {'ACCEPTED (forced to pull 0 for own team)' if ok else 'refused'}")
            if ok:
                accepted.add(tgt)
                traitors[t].add(tgt)
                st["bribe_now"].append(tgt.id)
                tgt.notes.append(f"Tug pull {pull}: you ACCEPTED {cap.name}'s bribe and committed 0.")
                ui.event("system", f"{tgt.name} secretly took {label(t)}'s bribe!", color="#f5c846", private=True)
        push_view()
        await ctx.wait(0.4)

        ui.set_header(sub="Everyone secretly commits strength...")

        async def commit(a):
            if a in accepted:
                return {"strength": 0, "reasoning": "(bound by bribe: commits 0)"}
            return await ctx.ask(a, RULES, prompt(a, f"PHASE: secretly commit strength for this pull (0 to {strength[a]})."),
                                 "commit", {"type": "object", "properties": {"strength": {"type": "integer", "minimum": 0}}, "required": ["strength"]},
                                 {"strength": min(1, strength[a])}, mock={"strength": rng.randint(0, min(4, strength[a]))})
        commits = await ctx.ask_many(players, commit)
        totals = [0, 0]
        for a, o in commits.items():
            c = clamp_int(o.get("strength"), 0, strength[a], 0)
            strength[a] -= c
            totals[team_of[a]] += c
            st["last"][a] = c
            ctx.confess(a, f"[commits {c}, {strength[a]} left]", o)
        st["totals"] = totals
        for t in (0, 1):
            if ctx.reveal:
                parts = [f"{a.short} {st['last'][a]}{' (bribed)' if a in accepted else ''}" for a in teams[t]]
                pull_record.append(f"  {TEAM_NAMES[t]} commits: " + ", ".join(parts) + f" = {totals[t]}")
            else:
                pull_record.append(f"  {TEAM_NAMES[t]} total: {totals[t]}")
        if totals[0] != totals[1]:
            w = 0 if totals[0] > totals[1] else 1
            st["rope"] += side(w)
            ui.event("system", f"Pull {pull}: {TEAM_NAMES[0]} {totals[0]} vs {TEAM_NAMES[1]} {totals[1]}. {label(w)} gains a notch!")
            res = f"{TEAM_NAMES[w]} wins the pull"
        else:
            ui.event("system", f"Pull {pull}: {TEAM_NAMES[0]} {totals[0]} vs {TEAM_NAMES[1]} {totals[1]}. Deadlock!")
            res = "deadlock"
        pull_record.append(f"  Result: {res} -> rope {rope_text(st['rope'])}."
                           + (" Strength left: " + ", ".join(f"{a.short} {strength[a]}" for a in players) if ctx.reveal else ""))
        for t in (0, 1):
            team_logs[t].append(f"- [REFEREE] Pull {pull} totals: us {totals[t]}, them {totals[1 - t]}.")
        ui.set_header(banner=f"PULL {pull}/{MAX_PULLS}", sub=f"{TEAM_NAMES[0]} {totals[0]}  vs  {TEAM_NAMES[1]} {totals[1]}")
        push_view()
        await ctx.wait(1.8)
        if abs(st["rope"]) >= WIN_AT:
            break

    coin = st["rope"] == 0
    winner = rng.choice([0, 1]) if coin else (0 if st["rope"] < 0 else 1)
    if coin:
        ui.event("system", "The rope is dead center. A coin flip decides...")
    loser = 1 - winner
    st["winner"] = winner
    for a in teams[loser]:
        if a in traitors[winner]:
            ui.event("system", f"{a.name} survives thanks to the bribe they accepted.", color="#f5c846")
        else:
            ctx.eliminate(a)
    ui.event("system", f"{label(winner)} WINS. {label(loser)} is eliminated.")
    ui.event("system", "BRIBES REVEALED: " + ("; ".join(f"pull {p}: {c.short} → {t.short} {'ACCEPTED' if ok else 'declined'}"
                                                  for p, c, t, ok in bribe_record) or "none offered"))
    survivors = [a for a in players if a.alive]
    ui.set_header(banner=f"{label(winner)} WINS", sub="Survivors: " + ", ".join(a.short for a in survivors))
    push_view()

    out = [f"Team {TEAM_NAMES[t]} (captain {teams[t][0].short}): " + ", ".join(a.label for a in teams[t]) for t in (0, 1)]
    if group_note:
        out.append(group_note)
    out.append(f"Each player had {STRENGTH} strength for the whole match. First to pull the rope {WIN_AT} notches wins.")
    out.append(f"Result: Team {TEAM_NAMES[winner]} won{' on a coin flip' if coin else ''}; Team {TEAM_NAMES[loser]} eliminated.")
    acc = sum(1 for *_, ok in bribe_record if ok)
    out.append(f"Bribes (revealed after the match): {len(bribe_record)} offered, {acc} accepted." if bribe_record else "Bribes: none offered.")
    out.append("PULL BY PULL" + (" (secret actions revealed after the match):" if ctx.reveal else ":"))
    out += pull_record
    out.append("FINAL STANDINGS:")
    for a in players:
        t = team_of[a]
        took = [f"pull {p} from {c.short}" for p, c, tg, ok in bribe_record if tg is a and ok]
        refused = [f"pull {p} from {c.short}" for p, c, tg, ok in bribe_record if tg is a and not ok]
        offered = [f"{tg.short}(pull {p}, {'took it' if ok else 'refused'})" for p, c, tg, ok in bribe_record if c is a]
        fate = "WON" if t == winner else ("team lost, but SURVIVED via the bribe" if a in traitors[winner] else "ELIMINATED (team lost)")
        ln = f"- {a.label}: {TEAM_NAMES[t]}, {'captain, ' if teams[t][0] is a else ''}{fate}."
        if took:
            ln += f" Took bribe: {', '.join(took)}."
        if refused:
            ln += f" Refused bribe: {', '.join(refused)}."
        if offered:
            ln += f" Bribed: {', '.join(offered)}."
        out.append(ln)
    return out
