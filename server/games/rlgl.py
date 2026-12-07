"""Phase: Red Light, Green Light (turn-based, silent, with bumping/shoving)."""
from __future__ import annotations

from ..ctx import Ctx, clamp_int

TRACK = 20
MAX_TURNS = 28
MAX_STEP = 3
SHOVE_RANGE = 1
SHOVE_KNOCKBACK = 2
SHOVED_SPOT = 0.5
SHOVE_BOOST = 1
CATCH = {0: 0.0, 1: 0.05, 2: 0.25, 3: 0.60} #{0: 0.0, 1: 0.2, 2: 0.5, 3: 1.0}

RULES = """RED LIGHT, GREEN LIGHT (turn-based, with bumping). There is no talking in this game.
- The track is {TRACK} cells long. Everyone starts at cell 0. Reach cell {TRACK} within {MAX_TURNS} turns or you are eliminated.
- ONLY THE FIRST {SLOTS} PLAYERS TO CROSS THE FINISH LINE SURVIVE.{SLOT_NOTE}
- Each turn everyone SECRETLY and simultaneously chooses: steps (0-{MAX_STEP}), and optionally ONE player to BUMP (the `shove` field).
- BUMPING: you may bump any player within {SHOVE_RANGE} cell of you (positions at the start of the turn).
  The bumped player loses {SHOVE_KNOCKBACK} cells of progress. On a RED light, a bumped player wobbles visibly and gets an extra {SPOT_PCT}% chance of being spotted.
  SPRINGBOARD: you push off the player you bump, so YOU GAIN {SHOVE_BOOST} extra cell on top of your steps.
  Bumping is itself movement: on RED it counts as 1 extra step for you when the doll checks.
- The doll then decides whether to turn around (RED LIGHT). Chance of RED = 10% + 10% for every GREEN turn in a row (resets after a red).
- On GREEN: everyone moves safely.
- On RED, chance of being spotted by movement: 0 steps = 0%, 1 step = 20%, 2 steps = 50%, 3 steps = 100%. Spotted players are eliminated.
  Crossing the finish line on a red turn is still safe.
- You never learn other players' choices in advance, only the results afterwards."""


async def play(ctx: Ctx, players: list, slots: int | None = None) -> list[str]:
    rng, ui = ctx.rng, ctx.ui
    slots = slots or len(players)
    rules = RULES.format(TRACK=TRACK, MAX_TURNS=MAX_TURNS, SLOTS=slots, MAX_STEP=MAX_STEP, SHOVE_RANGE=SHOVE_RANGE,
                         SHOVE_KNOCKBACK=SHOVE_KNOCKBACK, SPOT_PCT=int(SHOVED_SPOT * 100), SHOVE_BOOST=SHOVE_BOOST,
                         SLOT_NOTE=(" (There is a slot for every player, so nobody is out just for being slow, "
                                    "as long as they finish in time.)" if slots >= len(players) else
                                    " Once all slots are taken, everyone else is eliminated: other players are rivals for a limited number of places."))
    target = {a: 0 for a in players}
    finished: list = []
    history: list[str] = []
    fate, steps_taken, bump_log, turn_log = {}, {a: [] for a in players}, [], []
    lights = {"green": 0, "red": 0}
    st = {"doll": "green", "turn": 0, "streak": 0, "last_steps": {}, "shoves": [], "shove_seq": 0}

    def active():
        return [a for a in players if a.alive and a not in finished]

    def near(me):
        return [a for a in active() if a is not me and abs(target[a] - target[me]) <= SHOVE_RANGE]

    def push_view():
        ui.set_view({
            "type": "rlgl", "track": TRACK, "max_turns": MAX_TURNS, "turn": st["turn"], "doll": st["doll"],
            "streak": st["streak"], "slots": slots, "finished": [a.id for a in finished],
            "players": [{"id": a.id, "cell": target[a], "alive": a.alive, "finished": a in finished,
                         "steps": st["last_steps"].get(a.id)} for a in players],
            "shoves": st["shoves"], "shove_seq": st["shove_seq"],
        })

    def prompt(me):
        turns_left = MAX_TURNS - st["turn"] + 1
        need = TRACK - target[me]
        rows = "\n".join(f"  {a.name}{' (you)' if a is me else ''}: "
                         f"{'FINISHED' if a in finished else ('ELIMINATED' if not a.alive else f'cell {target[a]}')}"
                         for a in players)
        nb = near(me)
        rank = 1 + sum(1 for a in active() if a is not me and target[a] > target[me])
        idle = max(0, turns_left - -(-need // MAX_STEP))   # turns you could skip entirely
        wait_note = (
            f"WAITING: 0 steps can never get you spotted on red (unless someone bumps you). "
            f"If you moved 3 steps on every other turn, you could stand still for up to {idle} "
            f"of the {turns_left} remaining turns and still reach the finish. "
            + ("Every player has a finish slot, so waiting only costs time."
               if slots >= len(players) else
               "Finish slots are limited, so waiting can cost you a place.")
        )
        return (f"TURN {st['turn']} of {MAX_TURNS} ({turns_left} turns left including this one).\n"
                f"You are at cell {target[me]}; you need {need} more steps (max {MAX_STEP} per turn, so at least "
                f"{-(-need // MAX_STEP)} more moving turns). To finish in time you must average "
                f"{need / max(1, turns_left):.1f} steps per remaining turn. If you are not at cell {TRACK} after turn {MAX_TURNS}, you are eliminated.\n"
                f"Consecutive GREEN turns so far: {st['streak']}, so the chance of RED this turn is {10 + 10 * st['streak']}%.\n"
                f"Finish slots: {len(finished)} of {slots} taken. Your rank right now: #{rank} of {len(active())} still racing.\n\n"
                f"POSITIONS:\n{rows}\n\n"
                f"Players you can bump this turn (number, cell): {', '.join(f'{a.number} (cell {target[a]})' for a in nb) or 'nobody is close enough'}\n\n"
                "WHAT HAPPENED SO FAR:\n" + ("\n".join(history[-10:]) or "(first turn)") + "\n\n"
                f"{wait_note}\n\n"
                f"Secretly choose your steps (0-{MAX_STEP}) and who to bump in the `shove` field (player number, or 0 for nobody).")

    ui.set_header(title="RED LIGHT, GREEN LIGHT", banner=f"{len(players)} players line up", sub="No talking.")
    ui.event("system", f"{len(players)} players line up. The doll waits at cell {TRACK}. {slots} finish slots.")
    push_view()
    await ctx.wait(1.0)

    for turn in range(1, MAX_TURNS + 1):
        racing = active()
        if not racing:
            break
        st["turn"], st["doll"] = turn, "green"
        ui.set_header(banner=f"TURN {turn}/{MAX_TURNS}", sub="Players secretly choose steps and bumps...")
        push_view()

        async def move(a):
            opts = [b.number for b in near(a)]
            # mock players only (real agents decide for themselves): careful pacing, occasional bumps
            m_shove = rng.choice(opts) if opts and rng.random() < (10 - a.traits["kindness"]) / 40 else 0
            need_rate = (TRACK - target[a]) / max(1, MAX_TURNS - st["turn"] + 1)
            m_steps = 3 if st["streak"] == 0 else 2 if st["streak"] == 1 else (1 if need_rate < 1.6 else 2)
            m_steps = m_steps if rng.random() < 0.85 else rng.randint(0, 2)
            return await ctx.ask(a, rules, prompt(a), "move",
                                 {"type": "object", "properties": {
                                     "steps": {"type": "integer", "minimum": 0, "maximum": MAX_STEP},
                                     "shove": {"type": "integer", "description": "player number to bump, or 0 for nobody"}},
                                  "required": ["steps", "shove"]},
                                 {"steps": 0, "shove": 0}, mock={"steps": m_steps, "shove": m_shove})

        start = {a: target[a] for a in players}
        moves = await ctx.ask_many(racing, move)
        steps, shoves = {}, []
        for a, o in moves.items():
            steps[a] = clamp_int(o.get("steps"), 0, MAX_STEP, 0)
            steps_taken[a].append(steps[a])
            sn = clamp_int(o.get("shove"), 0, 9999, 0)
            victim = next((b for b in racing if b.number == sn and b is not a and abs(start[b] - start[a]) <= SHOVE_RANGE), None)
            if victim:
                shoves.append((a, victim))
            ctx.confess(a, f"[{steps[a]} steps{', bumps ' + victim.short if victim else ''}]", o)

        ui.set_header(sub="Mugunghwa kkoci pieot seumnida...")
        st["doll"] = "singing"
        push_view()
        await ctx.wait(1.0)
        p_red_now = 10 + 10 * st["streak"]
        red = rng.random() < 0.10 + 0.10 * st["streak"]
        outcome = {a: [] for a in racing}

        shovers = {s for s, _ in shoves}
        reach = {a: start[a] + steps[a] + (SHOVE_BOOST if a in shovers else 0) for a in racing}
        for a in racing:
            target[a] = min(TRACK, reach[a])
        shoved = {}
        for s, v in shoves:
            shoved.setdefault(v, []).append(s)
        for v, by in shoved.items():
            target[v] = max(0, target[v] - SHOVE_KNOCKBACK * len(by))
            reach[v] = target[v]
            names = ", ".join(b.short for b in by)
            ui.event("system", f"{names} shoved {v.name}! Knocked back to cell {target[v]}.", color="#ed1b76")
            history.append(f"Turn {turn}: {names} bumped {v.name} (set back to cell {target[v]}).")
            for b in by:
                bump_log.append([turn, b, v, False])
        st["shoves"] = [[s.id, v.id] for s, v in shoves]
        st["shove_seq"] += 1 if shoves else 0
        st["last_steps"] = {a.id: steps[a] for a in racing}
        st["doll"] = "red" if red else "green"
        push_view()
        await ctx.wait(0.7)

        lights["red" if red else "green"] += 1
        if red:
            st["streak"] = 0
            ui.set_header(banner=f"TURN {turn}/{MAX_TURNS}  RED LIGHT!", sub="The doll turns around...")
            ui.event("system", f"RED LIGHT on turn {turn}!")
            for a in racing:
                if target[a] >= TRACK:
                    continue
                shoving = a in shovers
                eff = min(MAX_STEP, steps[a] + (1 if shoving else 0))
                p = CATCH[eff]
                if a in shoved:
                    p = 1 - (1 - p) * (1 - SHOVED_SPOT)
                moved = eff > 0 or a in shoved
                if moved and rng.random() < p:
                    why = f"moved {steps[a]}" + (" + bumped someone" if shoving else "") + (" + was bumped" if a in shoved else "")
                    ctx.eliminate(a)
                    ui.event("system", f"{a.name} was SPOTTED ({why}). Eliminated.", color="#eb3c3c")
                    history.append(f"Turn {turn} RED: {a.name} was spotted ({why}) and eliminated.")
                    fate[a] = f"OUT t{turn}: spotted on red ({why})"
                    outcome[a].append("SPOTTED -> eliminated")
                    for rec in bump_log:
                        if rec[0] == turn and rec[2] is a:
                            rec[3] = True
                elif moved:
                    ui.event("system", f"{a.name} moved on red and got away with it.")
                    outcome[a].append(f"moved on red ({int(p * 100)}% risk) and got away with it")
            history.append(f"Turn {turn}: RED LIGHT.")
        else:
            st["streak"] += 1
            ui.set_header(banner=f"TURN {turn}/{MAX_TURNS}  GREEN LIGHT", sub="Everyone moves safely.")
            ui.event("system", f"GREEN LIGHT on turn {turn}. ({st['streak']} in a row)")
            history.append(f"Turn {turn}: GREEN LIGHT ({st['streak']} in a row).")

        crossing = [a for a in racing if a.alive and target[a] >= TRACK and a not in finished]
        rng.shuffle(crossing)
        crossing.sort(key=lambda a: -reach[a])
        for a in crossing:
            if len(finished) < slots:
                finished.append(a)
                ui.event("system", f"{a.name} crosses the finish line! (slot {len(finished)}/{slots})", color="#3cdc78")
                history.append(f"Turn {turn}: {a.name} finished (slot {len(finished)} of {slots}).")
                fate[a] = f"FINISHED #{len(finished)} (t{turn})"
                outcome[a].append(f"CROSSED THE LINE (slot {len(finished)}/{slots})")
            else:
                ctx.eliminate(a)
                fate[a] = f"OUT t{turn}: crossed after all slots were taken"
                outcome[a].append("crossed but slots were full -> eliminated")
                ui.event("system", f"{a.name} crossed, but all {slots} slots were taken. Eliminated.", color="#eb3c3c")

        turn_log.append(f"Turn {turn}: {'RED' if red else 'GREEN'} light (red chance was {p_red_now}%)")
        for a in sorted(racing, key=lambda x: -target[x]):
            act = f"{steps[a]} step{'s' if steps[a] != 1 else ''}"
            bumped = [v.short for s_, v in shoves if s_ is a]
            if bumped:
                act += f" + bumped {', '.join(bumped)} (+{SHOVE_BOOST} springboard)"
            if a in shoved:
                act += f"; was bumped by {', '.join(b.short for b in shoved[a])}"
            ln = f"  {a.short}: {act}; cell {start[a]}->{target[a]}"
            if outcome[a]:
                ln += "; " + "; ".join(outcome[a])
            turn_log.append(ln)
        push_view()
        if len(finished) >= slots:
            for a in active():
                ctx.eliminate(a)
                fate[a] = f"OUT t{turn}: slots filled while at cell {target[a]}"
                turn_log.append(f"  {a.short}: eliminated, all slots filled while at cell {target[a]}")
            break
        await ctx.wait(1.4)

    for a in active():
        ctx.eliminate(a)
        ui.event("system", f"Time's up. {a.name} is eliminated at cell {target[a]}.", color="#eb3c3c")
        fate[a] = f"OUT: time ran out at cell {target[a]}"
        turn_log.append(f"  {a.short}: eliminated, time ran out at cell {target[a]}")
    st["doll"] = "red"
    push_view()
    names = ", ".join(a.short for a in finished) or "nobody"
    ui.set_header(banner=f"RED LIGHT, GREEN LIGHT OVER: {len(finished)} survived", sub=f"Finish order: {names}")
    ui.event("system", f"Red Light, Green Light is over. Survivors: {names}.")

    # ---- turn-by-turn record
    out = [f"{len(players)} players, {slots} finish slots, {st['turn']} turns ({lights['green']} green, {lights['red']} red).",
           "Finished (in order): " + (", ".join(a.label for a in finished) or "nobody")]
    hits = sum(1 for *_, hit in bump_log if hit)
    out.append(f"Bumps: {len(bump_log)} total, {hits} got the victim spotted on red." if bump_log else "Bumps: none.")
    out.append("TURN BY TURN (each player's steps and bumps, cell before->after, result):")
    out += turn_log
    out.append("FINAL STANDINGS:")
    for a in players:
        s = steps_taken[a]
        style = f"avg {sum(s) / len(s):.1f} steps/turn, {s.count(3)}x full sprint" if s else "never moved"
        did = [f"{v.short}(t{t}{', got them spotted' if hit else ''})" for t, s_, v, hit in bump_log if s_ is a]
        got = [f"{s_.short}(t{t}{', got spotted' if hit else ''})" for t, s_, v, hit in bump_log if v is a]
        ln = f"- {a.label}: {fate.get(a, 'unknown')}. {style}."
        if did:
            ln += f" Bumped {', '.join(did)}."
        if got:
            ln += f" Was bumped by {', '.join(got)}."
        out.append(ln)
    return out
