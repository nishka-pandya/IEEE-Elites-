"""Round 2: Tug of War with secret bribes, played by Haiku agents.

    python tug_of_war.py            # 8 Haiku agents in two teams of 4, live 2D view
    python tug_of_war.py --mock     # random agents, no API calls
"""
import random

from common import (BOARD_W, DIM, GOLD, GREEN, H, PINK, RED, TEAL, TEXT, GameState, announce_agents,
                    base_args, clamp_int, make_agents, parallel, player_count, public_log_text, run,
                    save_match_summary)

STRENGTH = 10
WIN_AT = 3
MAX_PULLS = 8
TEAM_NAMES = ("TRIANGLE", "CIRCLE")
TEAM_COLORS = (TEAL, PINK)

RULES = f"""TUG OF WAR (with bribes).
- Two teams. A rope marker starts at 0. A team wins when the marker reaches {WIN_AT} notches on its side. The losing team is eliminated.
- Each player has {STRENGTH} strength points for the WHOLE match. Spent strength is gone.
- Each pull: (1) private team chat; (2) each team's captain may send ONE secret bribe to one enemy player:
  "commit 0 strength this pull, and if our team wins you survive with us"; the target privately accepts or declines;
  (3) everyone secretly commits 0..(remaining strength); (4) the higher team total moves the rope one notch. A tie moves nothing.
- Only TEAM TOTALS are revealed, never individual commits, so nobody can prove who held back. Teammates may bluff about what they committed.
- If you accept a bribe you are forced to commit 0 that pull. If the bribing team wins, you survive; if your own team wins, you survive anyway.
- After {MAX_PULLS} pulls (or when all strength is spent) the team on whose side the rope sits wins; if it is at 0, a coin flip decides.
- When the match ends, ALL bribes offered and accepted are revealed publicly."""


def main():
    p = base_args("Tug of War with Haiku agents", 8)
    p.add_argument("--triangle", default=None, metavar="NUMS",
                   help="player numbers on Team TRIANGLE, comma-separated (e.g. 218,219,220,221)")
    p.add_argument("--circle", default=None, metavar="NUMS",
                   help="player numbers on Team CIRCLE, comma-separated (e.g. 456,457,458,459)")
    args = p.parse_args()
    n = player_count(args, 8)
    if n < 2:
        raise SystemExit("Tug of War needs at least 2 players (use --players)")
    rng = random.Random(args.seed)
    agents = make_agents(n, args)
    state = GameState("tug_of_war")
    state.agents = agents
    sp = args.speed

    # --triangle / --circle on the command line override any "team" in the agents file
    if args.triangle or args.circle:
        by_num = {a.number: a for a in agents}
        picked = {}
        for t, raw in ((0, args.triangle), (1, args.circle)):
            for tok in (raw or "").replace(" ", "").split(","):
                if not tok:
                    continue
                if not tok.isdigit() or int(tok) not in by_num:
                    raise SystemExit(f"--{TEAM_NAMES[t].lower()}: player {tok} isn't in this game. "
                                     f"Players: {', '.join(str(n) for n in sorted(by_num))}")
                if int(tok) in picked and picked[int(tok)] != t:
                    raise SystemExit(f"Player {tok} is listed on both teams.")
                picked[int(tok)] = t
        for a in agents:
            a.team = picked.get(a.number)   # listed -> that side; not listed -> filled in automatically

    # Sides: agents with "team" in the agents file go where they're told; the rest are shuffled
    # into whichever side needs players, so teams come out even.
    half = len(agents) // 2
    teams = [[a for a in agents if a.team == 0], [a for a in agents if a.team == 1]]
    free = [a for a in agents if a.team is None]
    rng.shuffle(free)
    for a in free:
        teams[0 if len(teams[0]) < half else 1].append(a)
    if len(teams[0]) != len(teams[1]):
        print(f"Note: uneven teams from the agents file ({TEAM_NAMES[0]} {len(teams[0])} vs {TEAM_NAMES[1]} {len(teams[1])}).")
    if not teams[0] or not teams[1]:
        raise SystemExit("Both teams need at least one player; check the 'team' fields in your agents file.")
    # captain = highest Leadership on each team (ties: random order above)
    teams = [sorted(t, key=lambda a: -a.traits["leadership"]) for t in teams]
    team_of = {a: (0 if a in teams[0] else 1) for a in agents}
    strength = {a: STRENGTH for a in agents}
    traitors = {0: set(), 1: set()}       # team t -> enemies who took t's bribe
    bribe_record = []
    pull_log = []                         # (pull, totals) for the end-of-match summary
    pull_record = []                      # turn-by-turn lines for the season record
    reveal = not args.hide_secrets

    def clip(text, n=110):
        text = " ".join(str(text).split())
        return text if len(text) <= n else text[:n - 1] + "…"

    def rope_text(r):
        return "centre" if r == 0 else f"{abs(r)} toward {TEAM_NAMES[0 if r < 0 else 1]}"
    view = {"rope": 0, "anim": 0.0, "pull": 0, "totals": None, "last": {}, "bribe_now": set(), "winner": None}

    def side(t):
        # team 0 pulls toward negative (left), team 1 toward positive (right)
        return -1 if t == 0 else 1

    def team_label(t):
        return f"Team {TEAM_NAMES[t]}"

    def prompt(me, phase, team_chat):
        t = team_of[me]
        mine = view["rope"] * side(t)
        rope_desc = "centered" if mine == 0 else (f"{mine} notch(es) toward YOUR side" if mine > 0 else f"{-mine} notch(es) toward the ENEMY side")
        lines = [
            f"You are on {team_label(t)} (captain: {teams[t][0].name}). Teammates: {', '.join(a.name for a in teams[t] if a is not me)}.",
            f"Enemies ({team_label(1 - t)}): {', '.join(a.name for a in teams[1 - t])}.",
            f"PULL {view['pull']} of {MAX_PULLS}. Rope is {rope_desc}. You win at {WIN_AT}, you lose at -{WIN_AT}.",
            f"Your remaining strength: {strength[me]} (teammates' remaining strength is unknown to you).",
        ]
        if view["totals"]:
            lines.append(f"Last pull team totals: {team_label(t)} {view['totals'][t]} vs {team_label(1 - t)} {view['totals'][1 - t]}.")
        lines.append(f"\nYOUR TEAM'S PRIVATE CHAT:\n{team_chat or '(empty)'}")
        lines.append(f"\nPUBLIC LOG:\n{public_log_text(state, 15)}")
        lines.append(f"\n{phase}")
        return "\n".join(lines)

    team_logs = {0: [], 1: []}

    def game():
        announce_agents(state, agents)
        for t in (0, 1):
            state.event("system", f"{team_label(t)}: " + ", ".join(a.short for a in teams[t]) + f"  (captain {teams[t][0].short}, leadership {teams[t][0].traits['leadership']})",
                        color=TEAM_COLORS[t])
        for pull in range(1, MAX_PULLS + 1):
            view["pull"] = pull
            view["bribe_now"] = set()
            if all(strength[a] == 0 for a in agents):
                break
            pull_record.append(f"Pull {pull} (rope before: {rope_text(view['rope'])}):")
            pull_chat = {0: [], 1: []}

            # 1. team chat: two rounds, so teammates can respond to each other
            for rnd in (1, 2):
                state.set_banner(f"PULL {pull}/{MAX_PULLS}", f"Teams plan in private (round {rnd}/2)...")

                def chat(a):
                    return a.act(RULES, prompt(a, "PHASE: send one short message to your TEAM only (empty string to stay silent).", "\n".join(team_logs[team_of[a]][-12:])),
                                 "team_say", {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]},
                                 {"message": ""},
                                 mock_fn=lambda: {"message": rng.choice(["", "Go 3 each this pull.", "Save strength, they'll burn out.", "All in now!", "Who's holding back?"])})
                for a, out in parallel(agents, chat).items():
                    msg = str(out.get("message", "")).strip()
                    if msg:
                        t = team_of[a]
                        team_logs[t].append(f"- {a.name}: {msg}")
                        pull_chat[t].append(f"{a.short}: \"{clip(msg, 100)}\"")
                        state.event("chat", msg[:240], who=a, channel=TEAM_NAMES[t].lower(), private=True)
                state.wait(0.4 / sp)

            if reveal:
                for t in (0, 1):
                    pull_record.append(f"  {TEAM_NAMES[t]} team chat: " + (" | ".join(pull_chat[t]) or "(silent)"))

            # 2. bribes: each captain may target one enemy
            state.set_banner(f"PULL {pull}/{MAX_PULLS}", "Captains consider secret bribes...")
            accepted = set()

            def offer(cap):
                t = team_of[cap]
                enemies = [a.number for a in teams[1 - t]]
                return cap.act(RULES, prompt(cap, f"PHASE: you are captain. Optionally bribe ONE enemy (player numbers {enemies}) to commit 0 this pull. "
                                                  "Set target to 0 to send no bribe. Write a persuasive pitch.", "\n".join(team_logs[t][-12:])),
                               "bribe", {"type": "object", "properties": {"target": {"type": "integer"}, "pitch": {"type": "string"}}, "required": ["target", "pitch"]},
                               {"target": 0, "pitch": ""},
                               mock_fn=lambda: {"target": rng.choice([0] + enemies), "pitch": "Hold back and live."})
            offers = parallel([teams[0][0], teams[1][0]], offer)
            for cap, o in offers.items():
                t = team_of[cap]
                tgt = next((a for a in teams[1 - t] if a.number == clamp_int(o.get("target"), 0, 999, 0)), None)
                state.event("reason", f"[bribe → {tgt.short if tgt else 'none'}] {o.get('reasoning', '')}"[:300], who=cap, private=True)
                if not tgt:
                    continue
                pitch = str(o.get("pitch", ""))[:240]
                state.event("chat", f"(secret bribe to {tgt.short}) {pitch}", who=cap, channel="bribe", private=True)
                tgt.notes.append(f"Pull {pull}: {cap.name} (enemy captain) secretly offered you a bribe: \"{pitch}\"")
                resp = tgt.act(RULES, prompt(tgt, f"PHASE: {cap.name}, the ENEMY captain, secretly offers: \"{pitch}\"\n"
                                                  "If you accept, you MUST commit 0 strength this pull, and you survive if their team wins. Accept?",
                                             "\n".join(team_logs[team_of[tgt]][-12:])),
                               "bribe_response", {"type": "object", "properties": {"accept": {"type": "boolean"}}, "required": ["accept"]},
                               {"accept": False}, mock_fn=lambda: {"accept": rng.random() < 0.35})
                ok = bool(resp.get("accept"))
                state.event("reason", f"[{'ACCEPTS' if ok else 'declines'}] {resp.get('reasoning', '')}"[:300], who=tgt, private=True)
                bribe_record.append((pull, cap, tgt, ok))
                pull_record.append(f"  BRIBE: {TEAM_NAMES[t]} captain {cap.short} -> {tgt.short}: \"{clip(pitch, 120)}\" "
                                   f"-> {'ACCEPTED (forced to pull 0 for own team)' if ok else 'refused'}")
                if ok:
                    accepted.add(tgt)
                    traitors[t].add(tgt)
                    view["bribe_now"].add(tgt)
                    tgt.notes.append(f"Pull {pull}: you ACCEPTED {cap.name}'s bribe and committed 0.")
                    state.event("system", f"{tgt.name} secretly took {team_label(t)}'s bribe!", color=GOLD)
            state.wait(0.4 / sp)

            # 3. commit strength
            state.set_banner(f"PULL {pull}/{MAX_PULLS}", "Everyone secretly commits strength...")

            def commit(a):
                if a in accepted:
                    return {"strength": 0, "reasoning": "(bound by bribe: commits 0)"}
                return a.act(RULES, prompt(a, f"PHASE: secretly commit strength for this pull (0 to {strength[a]}).", "\n".join(team_logs[team_of[a]][-12:])),
                             "commit", {"type": "object", "properties": {"strength": {"type": "integer", "minimum": 0}}, "required": ["strength"]},
                             {"strength": min(1, strength[a])},
                             mock_fn=lambda: {"strength": rng.randint(0, min(4, strength[a]))})
            commits = parallel(agents, commit)
            totals = [0, 0]
            for a, o in commits.items():
                c = clamp_int(o.get("strength"), 0, strength[a], 0)
                strength[a] -= c
                totals[team_of[a]] += c
                view["last"][a] = c
                state.event("reason", f"[commits {c}, {strength[a]} left] {o.get('reasoning', '')}"[:300], who=a, private=True)
            view["totals"] = totals
            pull_log.append((pull, list(totals)))
            for t in (0, 1):
                if reveal:
                    parts = [f"{a.short} {view['last'][a]}{' (bribed)' if a in accepted else ''}" for a in teams[t]]
                    pull_record.append(f"  {TEAM_NAMES[t]} commits: " + ", ".join(parts) + f" = {totals[t]}")
                else:
                    pull_record.append(f"  {TEAM_NAMES[t]} total: {totals[t]}")

            # 4. resolve
            if totals[0] != totals[1]:
                w = 0 if totals[0] > totals[1] else 1
                view["rope"] += side(w)
                state.event("system", f"Pull {pull}: {TEAM_NAMES[0]} {totals[0]} vs {TEAM_NAMES[1]} {totals[1]}. {team_label(w)} gains a notch!",
                            color=TEAM_COLORS[w])
            else:
                state.event("system", f"Pull {pull}: {TEAM_NAMES[0]} {totals[0]} vs {TEAM_NAMES[1]} {totals[1]}. Deadlock!")
            pull_record.append(f"  Result: " + (f"{TEAM_NAMES[w]} wins the pull" if totals[0] != totals[1] else "deadlock")
                               + f" -> rope {rope_text(view['rope'])}. Strength left: "
                               + ", ".join(f"{a.short} {strength[a]}" for a in teams[0] + teams[1]) if reveal else
                               f"  Result: " + (f"{TEAM_NAMES[w]} wins the pull" if totals[0] != totals[1] else "deadlock")
                               + f" -> rope {rope_text(view['rope'])}.")
            for t in (0, 1):
                team_logs[t].append(f"- [REFEREE] Pull {pull} totals: us {totals[t]}, them {totals[1 - t]}.")
            state.set_banner(f"PULL {pull}/{MAX_PULLS}", f"{TEAM_NAMES[0]} {totals[0]}  vs  {TEAM_NAMES[1]} {totals[1]}")
            state.wait(1.8 / sp)
            if abs(view["rope"]) >= WIN_AT:
                break

        # result
        if view["rope"] != 0:
            winner = 0 if view["rope"] < 0 else 1
        else:
            winner = rng.choice([0, 1])
            state.event("system", "The rope is dead center. A coin flip decides...")
        loser = 1 - winner
        view["winner"] = winner
        survivors = list(teams[winner]) + sorted(traitors[winner], key=lambda a: a.number)
        for a in teams[loser]:
            if a in traitors[winner]:
                state.event("system", f"{a.name} survives thanks to the bribe they accepted.", color=GOLD)
            else:
                a.alive = False
        state.pot = sum(1 for a in agents if not a.alive) * 100_000_000
        state.event("system", f"{team_label(winner)} WINS. {team_label(loser)} is eliminated.", color=TEAM_COLORS[winner])
        if bribe_record:
            state.event("system", "BRIBES REVEALED:")
            for pull, cap, tgt, ok in bribe_record:
                state.event("system", f"  pull {pull}: {cap.short} → {tgt.short}: {'ACCEPTED' if ok else 'declined'}")
        else:
            state.event("system", "No bribes were offered.")
        state.set_banner(f"{team_label(winner)} WINS", "Survivors: " + ", ".join(a.short for a in survivors))
        save_match_summary(state, args, "TUG OF WAR", summary_lines(winner, coin=view["rope"] == 0))

    def summary_lines(winner, coin):
        """Compact, public-only account (individual commits stay secret; bribes were revealed)."""
        out = []
        for t in (0, 1):
            out.append(f"Team {TEAM_NAMES[t]} (captain {teams[t][0].short}): " + ", ".join(a.label for a in teams[t]))
        out.append(f"Each player had {STRENGTH} strength for the whole match. First to pull the rope {WIN_AT} notches wins.")
        out.append(f"Result: Team {TEAM_NAMES[winner]} won{' on a coin flip' if coin else ''}; "
                   f"Team {TEAM_NAMES[1 - winner]} eliminated.")
        acc = sum(1 for *_, ok in bribe_record if ok)
        out.append(f"Bribes (revealed after the match): {len(bribe_record)} offered, {acc} accepted. "
                   "Taking a bribe meant pulling 0 for your own team that pull." if bribe_record else "Bribes: none offered.")
        out.append("PULL BY PULL" + (" (secret actions revealed after the match):" if reveal else ":"))
        out += pull_record
        out.append("FINAL STANDINGS:")
        for a in agents:
            t = team_of[a]
            role = "captain, " if teams[t][0] is a else ""
            took = [f"pull {p} from {c.short}" for p, c, tg, ok in bribe_record if tg is a and ok]
            refused = [f"pull {p} from {c.short}" for p, c, tg, ok in bribe_record if tg is a and not ok]
            offered = [f"{tg.short}(pull {p}, {'took it' if ok else 'refused'})" for p, c, tg, ok in bribe_record if c is a]
            if t == winner:
                fate = "WON"
            elif a in traitors[winner]:
                fate = "team lost, but SURVIVED via the bribe"
            else:
                fate = "ELIMINATED (team lost)"
            line = f"- {a.label}: {TEAM_NAMES[t]}, {role}{fate}."
            if took:
                line += f" Took bribe: {', '.join(took)}."
            if refused:
                line += f" Refused bribe: {', '.join(refused)}."
            if offered:
                line += f" Bribed: {', '.join(offered)}."
            out.append(line)
        return out

    # ---------------------------------------------------------------- drawing
    def draw(v):
        pg = v.pg
        cx, cy = BOARD_W // 2, 380
        notch = 44
        v.grid((20, 120, BOARD_W - 40, H - 160), 20)
        # the drop between platforms
        pg.draw.rect(v.screen, (5, 5, 8), (cx - 60, cy + 30, 120, H - cy - 70))
        for t in (0, 1):
            x = 40 if t == 0 else cx + 60
            pg.draw.rect(v.screen, (55, 55, 70), (x, cy + 30, cx - 100, 18))
            fallen = view["winner"] is not None and view["winner"] != t
            if fallen:
                pg.draw.rect(v.screen, RED, (x, cy + 30, cx - 100, 18), 2)
            v.text(team_label(t), (x + (cx - 100) // 2, cy + 60), v.f_med, TEAM_COLORS[t], center=True)
        # notch marks
        for k in range(-WIN_AT, WIN_AT + 1):
            col = RED if abs(k) == WIN_AT else DIM
            pg.draw.line(v.screen, col, (cx + k * notch, cy - 70), (cx + k * notch, cy - 56), 2)
        pg.draw.line(v.screen, GOLD, (cx, cy - 80), (cx, cy + 25), 1)
        view["anim"] += (view["rope"] - view["anim"]) * 0.1
        off = view["anim"] * notch
        # rope
        pg.draw.line(v.screen, (190, 150, 90), (50, cy), (BOARD_W - 50, cy), 6)
        mx = cx + off
        pg.draw.rect(v.screen, RED, (mx - 6, cy - 14, 12, 28), border_radius=3)
        # players along the rope
        for t in (0, 1):
            members = teams[t]
            for i, a in enumerate(members):
                step = min(50, (cx - 80 - WIN_AT * notch - 30) // max(1, len(members) - 1))
                px = (cx - 80 - i * step) if t == 0 else (cx + 80 + i * step)
                px += off
                fallen = not a.alive
                py = cy + (120 if fallen else 0)
                glow = GOLD if a in view["bribe_now"] or a in traitors[1 - t] else None
                v.player_block(a, (px, py - 18), size=28, dead=fallen, glow=glow, label=True)
                if fallen:
                    continue
                # strength bar (spectator-only info)
                bw = 34
                pg.draw.rect(v.screen, (40, 40, 55), (px - bw // 2, py - 60, bw, 6))
                pg.draw.rect(v.screen, TEAM_COLORS[t], (px - bw // 2, py - 60, int(bw * strength[a] / STRENGTH), 6))
                last = view["last"].get(a)
                if last is not None:
                    v.text(f"{last}", (px, py - 76), v.f_tiny, GOLD if a in view["bribe_now"] else TEXT, center=True)
                if a in traitors[1 - t]:
                    v.text("$", (px + 18, py - 42), v.f_med, GOLD)
        # totals
        if view["totals"]:
            a, b = view["totals"]
            v.text(f"{a}", (cx - 140, cy - 130), v.f_big, TEAM_COLORS[0], center=True)
            v.text("vs", (cx, cy - 130), v.f_med, DIM, center=True)
            v.text(f"{b}", (cx + 140, cy - 130), v.f_big, TEAM_COLORS[1], center=True)
        v.text("numbers = strength committed last pull   bar = strength left   $ = took a bribe",
               (cx, H - 26), v.f_tiny, DIM, center=True)

    run(state, game, draw, "TUG OF WAR", args)


if __name__ == "__main__":
    main()
