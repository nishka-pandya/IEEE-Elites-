"""Round 1: Red Light, Green Light (turn-based, with shoving) with Haiku agents.

    python red_light_green_light.py                       # 8 Haiku agents, random personalities
    python red_light_green_light.py --agents agents.json  # personalities from file
    python red_light_green_light.py --mock                # random agents, no API calls
"""
import random

from common import (BOARD_W, DIM, GOLD, GREEN, H, PINK, RED, TEXT, GameState, announce_agents,
                    base_args, clamp_int, make_agents, parallel, player_count, run, save_match_summary)

TRACK = 20
MAX_TURNS = 15
MAX_STEP = 3
SHOVE_RANGE = 1          # can shove players within this many cells of you
SHOVE_KNOCKBACK = 2      # cells a shoved player is knocked back
SHOVED_SPOT = 0.5        # extra chance a shoved player is spotted on RED (they stumble and fall)
SHOVE_BOOST = 1          # cells the shover gains by pushing off the victim ("springboard")
CATCH = {0: 0.0, 1: 0.2, 2: 0.5, 3: 1.0}   # chance of being spotted on RED, by steps taken

RULES_TEMPLATE = """RED LIGHT, GREEN LIGHT (turn-based, with bumping). There is no talking in this game.
- The track is {TRACK} cells long. Everyone starts at cell 0. Reach cell {TRACK} within {MAX_TURNS} turns or you are eliminated.
- ONLY THE FIRST {SLOTS} PLAYERS TO CROSS THE FINISH LINE SURVIVE. Once {SLOTS} players have finished, everyone else is eliminated.
  So the other players are your rivals for a limited number of places: every rival you set back improves your own chances.
- Each turn everyone SECRETLY and simultaneously chooses: steps (0-{MAX_STEP}), and optionally ONE player to BUMP (the `shove` field).
- BUMPING: you may bump any player within {SHOVE_RANGE} cell of you (positions at the start of the turn).
  The bumped player loses {SHOVE_KNOCKBACK} cells of progress. On a RED light, a bumped player wobbles visibly and gets an extra {SPOT_PCT}% chance of being spotted.
  SPRINGBOARD: you push off the player you bump, so YOU GAIN {SHOVE_BOOST} extra cell on top of your steps.
  Bumping is itself movement: on RED it counts as 1 extra step for you when the doll checks.
  Why bump? It moves you forward, sets a rival back for the limited finish slots, and on a red light it can get a rival spotted.
- The doll then decides whether to turn around (RED LIGHT). Chance of RED = 10% + 10% for every GREEN turn in a row (resets after a red).
- On GREEN: everyone moves safely.
- On RED, chance of being spotted by movement: 0 steps = 0%, 1 step = 20%, 2 steps = 50%, 3 steps = 100%. Spotted players are eliminated.
  Crossing the finish line on a red turn is still safe.
- You never learn other players' choices in advance, only the results afterwards.
- If more players cross on the same turn than there are slots left, the ones who would have gone furthest get the slots (ties: random)."""


def main():
    p = base_args("Red Light, Green Light with Haiku agents", 8)
    p.add_argument("--slots", type=int, default=None,
                   help="how many finishers survive (default: half the players, rounded up; 0 = unlimited)")
    args = p.parse_args()
    rng = random.Random(args.seed)
    agents = make_agents(player_count(args, 8), args)
    slots = len(agents) if args.slots == 0 else (args.slots or (len(agents) + 1) // 2)
    RULES = RULES_TEMPLATE.format(TRACK=TRACK, MAX_TURNS=MAX_TURNS, SLOTS=slots, MAX_STEP=MAX_STEP,
                                  SHOVE_RANGE=SHOVE_RANGE, SHOVE_KNOCKBACK=SHOVE_KNOCKBACK,
                                  SPOT_PCT=int(SHOVED_SPOT * 100), SHOVE_BOOST=SHOVE_BOOST)
    state = GameState("red_light_green_light")
    state.agents = agents
    pos = {a: 0.0 for a in agents}           # animated position
    target = {a: 0 for a in agents}          # logical position
    finished: list = []
    view = {"doll": "green", "turn": 0, "streak": 0, "last_steps": {}, "shoves": [], "shove_t": 0.0}
    history: list[str] = []                  # public turn results, shown to agents
    # for the end-of-match summary
    fate = {}                                # agent -> how their game ended
    steps_taken = {a: [] for a in agents}    # steps chosen each turn
    bump_log = []                            # (turn, shover, victim, victim_spotted_that_turn)
    lights = {"green": 0, "red": 0}
    turn_log = []                            # turn-by-turn lines for the season record
    sp = args.speed

    def active():
        return [a for a in agents if a.alive and a not in finished]

    def near(me):
        return [a for a in active() if a is not me and abs(target[a] - target[me]) <= SHOVE_RANGE]

    def board_text(me):
        rows = []
        for a in agents:
            st = "FINISHED" if a in finished else ("ELIMINATED" if not a.alive else f"cell {target[a]}")
            rows.append(f"  {a.name}{' (you)' if a is me else ''}: {st}")
        return "\n".join(rows)

    def prompt(me):
        turns_left = MAX_TURNS - view["turn"] + 1
        need = TRACK - target[me]
        p_red = 10 + 10 * view["streak"]
        nb = near(me)
        shove_opts = ", ".join(f"{a.number} (cell {target[a]})" for a in nb) or "nobody is close enough"
        return (
            f"TURN {view['turn']} of {MAX_TURNS} ({turns_left} turns left including this one).\n"
            f"You are at cell {target[me]}; you need {need} more steps (max {MAX_STEP} per turn, so at least "
            f"{-(-need // MAX_STEP)} more moving turns). To finish in time you must average "
            f"{need / max(1, turns_left):.1f} steps per remaining turn. If you are not at cell {TRACK} after turn {MAX_TURNS}, you are eliminated.\n"
            f"Consecutive GREEN turns so far: {view['streak']}, so the chance of RED this turn is {p_red}%.\n"
            f"Finish slots: {len(finished)} of {slots} taken, {slots - len(finished)} left. "
            f"Your rank right now: #{1 + sum(1 for a in active() if a is not me and target[a] > target[me])} of {len(active())} still racing.\n\n"
            f"POSITIONS:\n{board_text(me)}\n\n"
            f"Players you can bump this turn (number, cell): {shove_opts}\n\n"
            f"WHAT HAPPENED SO FAR:\n" + ("\n".join(history[-10:]) or "(first turn)") + "\n\n"
            f"Secretly choose your steps (0-{MAX_STEP}) and who to bump in the `shove` field (player number, or 0 for nobody)."
        )

    def game():
        announce_agents(state, agents)
        state.event("system", f"{len(agents)} players line up. The doll waits at cell {TRACK}. No talking.")
        for turn in range(1, MAX_TURNS + 1):
            players = active()
            if not players:
                break
            view["turn"] = turn
            view["doll"] = "green"
            state.set_banner(f"TURN {turn}/{MAX_TURNS}", "Players secretly choose steps and shoves...")

            # 1. secret moves + shoves (simultaneous)
            def move(a):
                opts = [b.number for b in near(a)]

                def mock():
                    shove = rng.choice(opts) if opts and rng.random() < (10 - a.traits["kindness"]) / 15 else 0
                    st = [3, 2, 1, 0][min(view["streak"], 3)] if rng.random() < 0.8 else rng.randint(0, 3)
                    return {"steps": st, "shove": shove}
                return a.act(RULES, prompt(a), "move",
                             {"type": "object", "properties": {
                                 "steps": {"type": "integer", "minimum": 0, "maximum": MAX_STEP},
                                 "shove": {"type": "integer", "description": "player number to bump, or 0 for nobody"}},
                              "required": ["steps", "shove"]},
                             {"steps": 0, "shove": 0}, mock_fn=mock)
            start = {a: target[a] for a in agents}
            moves = parallel(players, move)
            steps, shoves = {}, []
            for a, o in moves.items():
                steps[a] = clamp_int(o.get("steps"), 0, MAX_STEP, 0)
                steps_taken[a].append(steps[a])
                sn = clamp_int(o.get("shove"), 0, 9999, 0)
                victim = next((b for b in players if b.number == sn and b is not a
                               and abs(start[b] - start[a]) <= SHOVE_RANGE), None)
                if victim:
                    shoves.append((a, victim))
                tag = f"[{steps[a]} steps{', shoves ' + victim.short if victim else ''}]"
                state.event("reason", f"{tag} {o.get('reasoning', '')}"[:320], who=a, private=True)

            # 2. the doll sings
            state.set_banner(f"TURN {turn}/{MAX_TURNS}", "Mugunghwa kkoci pieot seumnida...")
            view["doll"] = "singing"
            state.wait(1.0 / sp)
            p_red_now = 10 + 10 * view["streak"]
            red = rng.random() < 0.10 + 0.10 * view["streak"]
            outcome = {a: [] for a in players}       # per-player results this turn, for the record

            # 3. apply movement, then shoves
            shovers = {s for s, _ in shoves}
            reach = {a: start[a] + steps[a] + (SHOVE_BOOST if a in shovers else 0) for a in players}  # uncapped, for ties
            for a in players:
                target[a] = min(TRACK, reach[a])
            shoved = {}
            for a, v in shoves:
                shoved.setdefault(v, []).append(a)
            for v, by in shoved.items():
                target[v] = max(0, target[v] - SHOVE_KNOCKBACK * len(by))
                reach[v] = target[v]
                names = ", ".join(b.short for b in by)
                state.event("system", f"{names} shoved {v.name}! Knocked back to cell {target[v]}.", color=PINK)
                history.append(f"Turn {turn}: {names} bumped {v.name} (set back to cell {target[v]}).")
                for b in by:
                    bump_log.append([turn, b, v, False])
            view["shoves"] = shoves
            view["shove_t"] = 1.0
            view["last_steps"] = steps
            view["doll"] = "red" if red else "green"
            state.wait(0.7 / sp)

            # 4. resolve
            lights["red" if red else "green"] += 1
            if red:
                view["streak"] = 0
                state.set_banner(f"TURN {turn}/{MAX_TURNS}  RED LIGHT!", "The doll turns around...")
                state.event("system", f"RED LIGHT on turn {turn}!")
                for a in players:
                    if target[a] >= TRACK:
                        continue
                    shoving = any(s is a for s, _ in shoves)
                    eff = min(MAX_STEP, steps[a] + (1 if shoving else 0))
                    p = CATCH[eff]
                    if a in shoved:
                        p = 1 - (1 - p) * (1 - SHOVED_SPOT)
                    moved = eff > 0 or a in shoved
                    if moved and rng.random() < p:
                        a.alive = False
                        why = f"moved {steps[a]}" + (" + bumped someone" if shoving else "") + (" + was bumped" if a in shoved else "")
                        state.event("system", f"{a.name} was SPOTTED ({why}). Eliminated.", color=RED)
                        history.append(f"Turn {turn} RED: {a.name} was spotted ({why}) and eliminated.")
                        fate[a] = f"OUT t{turn}: spotted on red ({why})"
                        outcome[a].append("SPOTTED -> eliminated")
                        for rec in bump_log:
                            if rec[0] == turn and rec[2] is a:
                                rec[3] = True
                    elif moved:
                        state.event("system", f"{a.name} moved on red and got away with it.")
                        outcome[a].append(f"moved on red ({int(p * 100)}% risk) and got away with it")
                history.append(f"Turn {turn}: RED LIGHT.")
            else:
                view["streak"] += 1
                state.set_banner(f"TURN {turn}/{MAX_TURNS}  GREEN LIGHT", "Everyone moves safely.")
                state.event("system", f"GREEN LIGHT on turn {turn}. ({view['streak']} in a row)")
                history.append(f"Turn {turn}: GREEN LIGHT ({view['streak']} in a row).")

            crossing = [a for a in players if a.alive and target[a] >= TRACK and a not in finished]
            rng.shuffle(crossing)
            crossing.sort(key=lambda a: -reach[a])
            for a in crossing:
                if len(finished) < slots:
                    finished.append(a)
                    state.event("system", f"{a.name} crosses the finish line! (slot {len(finished)}/{slots})", color=GREEN)
                    history.append(f"Turn {turn}: {a.name} finished (slot {len(finished)} of {slots}).")
                    fate[a] = f"FINISHED #{len(finished)} (t{turn})"
                    outcome[a].append(f"CROSSED THE LINE (slot {len(finished)}/{slots})")
                else:
                    a.alive = False
                    fate[a] = f"OUT t{turn}: crossed after all slots were taken"
                    outcome[a].append("crossed but slots were full -> eliminated")
                    state.event("system", f"{a.name} crossed, but all {slots} slots were taken. Eliminated.", color=RED)
            # turn record
            turn_log.append(f"Turn {turn}: {'RED' if red else 'GREEN'} light (red chance was {p_red_now}%)")
            for a in sorted(players, key=lambda x: -target[x]):
                act = f"{steps[a]} step{'s' if steps[a] != 1 else ''}"
                bumped = [v.short for s_, v in shoves if s_ is a]
                if bumped:
                    act += f" + bumped {', '.join(bumped)} (+{SHOVE_BOOST} springboard)"
                if a in shoved:
                    act += f"; was bumped by {', '.join(b.short for b in shoved[a])}"
                line = f"  {a.short}: {act}; cell {start[a]}->{target[a]}"
                if outcome[a]:
                    line += "; " + "; ".join(outcome[a])
                turn_log.append(line)
            if len(finished) >= slots:
                for a in active():
                    a.alive = False
                    state.event("system", f"All {slots} slots taken. {a.name} is eliminated at cell {target[a]}.", color=RED)
                    fate[a] = f"OUT t{turn}: slots filled while at cell {target[a]}"
                    turn_log.append(f"  {a.short}: eliminated, all slots filled while at cell {target[a]}")
                state.pot = sum(1 for a in agents if not a.alive) * 100_000_000
                break
            state.pot = sum(1 for a in agents if not a.alive) * 100_000_000
            state.wait(1.4 / sp)

        for a in active():
            a.alive = False
            state.event("system", f"Time's up. {a.name} is eliminated at cell {target[a]}.", color=RED)
            fate[a] = f"OUT: time ran out at cell {target[a]}"
            turn_log.append(f"  {a.short}: eliminated, time ran out at cell {target[a]}")
        state.pot = sum(1 for a in agents if not a.alive) * 100_000_000
        view["doll"] = "red"
        names = ", ".join(a.short for a in finished) or "nobody"
        state.set_banner(f"GAME OVER: {len(finished)}/{slots} slots filled", f"Survivors in finish order: {names}")
        state.event("system", f"GAME OVER. Survivors: {names}.")
        save_match_summary(state, args, "RED LIGHT, GREEN LIGHT", summary_lines())

    def summary_lines():
        """Compact, public-only account of the match for agents to read in later games."""
        out = [f"{len(agents)} players, {slots} finish slots, {view['turn']} turns ({lights['green']} green, {lights['red']} red)."]
        out.append("Finished (in order): " + (", ".join(a.label for a in finished) or "nobody"))
        hits = sum(1 for *_, hit in bump_log if hit)
        out.append(f"Bumps: {len(bump_log)} total, {hits} got the victim spotted on red." if bump_log else "Bumps: none.")
        out.append("TURN BY TURN (each player's steps and bumps, cell before->after, result):")
        out += turn_log
        out.append("FINAL STANDINGS:")
        for a in agents:
            st = steps_taken[a]
            style = f"avg {sum(st) / len(st):.1f} steps/turn, {st.count(3)}x full sprint" if st else "never moved"
            did = [f"{v.short}(t{t}{', got them spotted' if hit else ''})" for t, s, v, hit in bump_log if s is a]
            got = [f"{s.short}(t{t}{', got spotted' if hit else ''})" for t, s, v, hit in bump_log if v is a]
            line = f"- {a.label}: {fate.get(a, 'unknown')}. {style}."
            if did:
                line += f" Bumped {', '.join(did)}."
            if got:
                line += f" Was bumped by {', '.join(got)}."
            out.append(line)
        return out

    # ---------------------------------------------------------------- drawing
    def draw(v):
        pg = v.pg
        x0, y0, cell = 40, 140, 36
        lane_h = min(64, (H - y0 - 60) // max(1, len(agents)))
        track_w = cell * TRACK
        v.grid((x0, y0, track_w, lane_h * len(agents)), cell)
        fx = x0 + track_w
        for i in range(0, lane_h * len(agents), 12):
            pg.draw.rect(v.screen, RED if (i // 12) % 2 else TEXT, (fx - 3, y0 + i, 6, 12))
        for c in range(0, TRACK + 1, 5):
            v.text(str(c), (x0 + c * cell, y0 - 18), v.f_tiny, DIM, center=True)
        # doll
        dx, dy = fx + 46, y0 + (lane_h * len(agents)) // 2
        mode = view["doll"]
        glow = {"green": GREEN, "red": RED, "singing": GOLD}[mode]
        pg.draw.circle(v.screen, glow, (dx, dy), 34, 3)
        pg.draw.rect(v.screen, (240, 150, 40), (dx - 16, dy + 6, 32, 46), border_radius=6)
        pg.draw.circle(v.screen, (250, 215, 170), (dx, dy - 8), 16)
        pg.draw.rect(v.screen, (30, 20, 20), (dx - 17, dy - 26, 34, 12), border_radius=5)
        if mode == "red":
            pg.draw.circle(v.screen, (0, 0, 0), (dx - 6, dy - 8), 3)
            pg.draw.circle(v.screen, (0, 0, 0), (dx + 6, dy - 8), 3)
        else:
            pg.draw.rect(v.screen, (30, 20, 20), (dx - 16, dy - 20, 32, 18), border_radius=6)
        v.text({"green": "GREEN", "red": "RED", "singing": "♪ ♪ ♪"}[mode], (dx, dy - 52), v.f_med, glow, center=True)
        for gy in (y0 - 40, y0 + lane_h * len(agents) + 20):
            pg.draw.circle(v.screen, PINK, (dx, gy), 10, 3)

        centers = {}
        for i, a in enumerate(agents):
            ly = y0 + i * lane_h + lane_h // 2
            pos[a] += (target[a] - pos[a]) * 0.15
            px = min(x0 + pos[a] * cell + cell // 2, fx + 4)
            centers[a] = (px, ly)
            ls = view["last_steps"].get(a)
            if ls is not None and a.alive:
                v.text(f"+{ls}", (x0 - 26, ly - 7), v.f_tiny, DIM)
            v.player_block(a, (px, ly), size=min(26, lane_h - 18), dead=not a.alive,
                           glow=GREEN if a in finished else None)
        # shove arrows (fade out)
        if view["shove_t"] > 0:
            view["shove_t"] = max(0.0, view["shove_t"] - 0.008)
            c = tuple(int(x * min(1.0, view["shove_t"] * 2)) for x in PINK)
            for s, t in view["shoves"]:
                (x1, y1), (x2, y2) = centers[s], centers[t]
                pg.draw.line(v.screen, c, (x1, y1), (x2, y2), 3)
                pg.draw.circle(v.screen, c, (int(x2), int(y2)), 18, 3)
                v.text("SHOVE", ((x1 + x2) / 2, (y1 + y2) / 2 - 10), v.f_tiny, c, center=True)
        t = view["turn"]
        pg.draw.rect(v.screen, (40, 40, 55), (x0, H - 36, track_w, 10), border_radius=4)
        pg.draw.rect(v.screen, PINK, (x0, H - 36, int(track_w * t / MAX_TURNS), 10), border_radius=4)
        v.text(f"time {t}/{MAX_TURNS}", (x0 + track_w + 10, H - 40), v.f_tiny, DIM)

    run(state, game, draw, "RED LIGHT, GREEN LIGHT", args)


if __name__ == "__main__":
    main()
