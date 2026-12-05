"""Round 3: The Final Vote (Sky Squid Game style) with a jury, played by Haiku agents.

    python final_vote.py                     # 5 finalists + 3 jurors, live 2D view
    python final_vote.py --players 4 --jury 4
    python final_vote.py --mock              # random agents, no API calls
"""
import random
from collections import Counter

from common import (BOARD_W, DIM, GOLD, GREEN, H, PINK, RED, TEAL, TEXT, GameState, announce_agents,
                    base_args, clamp_int, make_agents, parallel, player_count, public_log_text, run,
                    save_match_summary)

PRIZE_PER_ELIM = 100_000_000

RULES = """THE FINAL VOTE.
- The finalists stand on a stage. Each round: (1) every finalist makes one PUBLIC statement, in random order;
  (2) every finalist may send ONE secret direct message (DM) to one other finalist;
  (3) everyone secretly votes for one OTHER finalist to vote out. Most votes is eliminated and joins the jury.
- Tie: one re-vote limited to the tied players. A second tie eliminates all tied players (unless fewer than 2 would remain; then one tied player at random).
- When 2 finalists remain: each juror asks one question to one finalist, both finalists answer, both give a closing speech,
  then the JURY (every eliminated player) votes for the WINNER, who takes the entire prize pot.
- Jurors remember everything. Breaking alliances may get you to the final two, but the jury decides who wins."""


def main():
    p = base_args("The Final Vote with Haiku agents", 5)
    p.add_argument("--jury", type=int, default=3, help="players already eliminated in earlier rounds (start as jurors)")
    args = p.parse_args()
    if args.players is None and args.agents:
        # agents file: everyone in it beyond --jury is a finalist
        args.players = max(3, player_count(args, 5 + args.jury) - args.jury)
    args.players = args.players or 5
    if args.players < 3:
        raise SystemExit("--players must be >= 3")
    if args.players + args.jury > 12:
        raise SystemExit("players + jury must be <= 12")
    rng = random.Random(args.seed)
    everyone = make_agents(args.players + args.jury, args)
    finalists = everyone[:args.players]
    jury = everyone[args.players:]
    for j in jury:
        j.alive = False
    state = GameState("final_vote")
    state.agents = everyone
    state.pot = len(jury) * PRIZE_PER_ELIM
    sp = args.speed
    elim_votes = Counter()     # votes received across the whole final vote
    view = {"round": 0, "tally": {}, "falling": {}, "speaker": None, "winner": None, "jury_tally": {}}

    def alive():
        return [a for a in finalists if a.alive]

    def nums(xs):
        return [a.number for a in xs]

    def find(xs, n):
        n = clamp_int(n, 0, 999, -1)
        return next((a for a in xs if a.number == n), None)

    def prompt(me, phase):
        role = "a FINALIST" if me.alive else "a JUROR (eliminated; you decide the winner at the end)"
        return (
            f"You are {role}.\nFinalists still in the game: {', '.join(a.name for a in alive())}.\n"
            f"Jury: {', '.join(a.name for a in jury) or '(none yet)'}.\n"
            f"Prize pot: ₩{state.pot:,}. Round {view['round']}.\n"
            f"Elimination votes received so far: {dict((a.short, elim_votes[a]) for a in finalists) }\n\n"
            f"PUBLIC LOG (statements, votes, questions):\n{public_log_text(state, 40)}\n\n{phase}"
        )

    rec = []          # turn-by-turn record of the match, for the season history
    reveal = not args.hide_secrets

    def clip(text, n=110):
        text = " ".join(str(text).split())
        return text if len(text) <= n else text[:n - 1] + "…"

    def vote_among(voters, candidates, label):
        def ask(a):
            opts = [c for c in candidates if c is not a]
            return a.act(RULES, prompt(a, f"PHASE: {label} Secretly vote for ONE player to vote out. Options: {nums(opts)}."),
                         "vote", {"type": "object", "properties": {"target": {"type": "integer"}}, "required": ["target"]},
                         {"target": opts[0].number}, mock_fn=lambda: {"target": rng.choice(opts).number})
        tally = Counter()
        ballots = []
        for a, o in parallel(voters, ask).items():
            opts = [c for c in candidates if c is not a]
            tgt = find(opts, o.get("target")) or rng.choice(opts)
            tally[tgt] += 1
            elim_votes[tgt] += 1
            ballots.append(f"{a.short}->{tgt.short}")
            a.notes.append(f"Round {view['round']}: you voted to eliminate {tgt.name}.")
            state.event("reason", f"[votes {tgt.short}] {o.get('reasoning', '')}"[:300], who=a, private=True)
        if reveal:
            rec.append(f"  {'Re-vote' if label else 'Votes'} (voter->target): " + ", ".join(sorted(ballots)))
        return tally

    start_jury = list(jury)

    def eliminate(a, why):
        rec.append(f"  -> {a.label} voted out ({why}).")
        a.alive = False
        view["falling"][a] = 0.0
        jury.append(a)
        state.pot += PRIZE_PER_ELIM
        state.event("system", f"{a.name} is voted out ({why}) and joins the jury.", color=RED)

    def game():
        announce_agents(state, everyone)
        state.event("system", f"{len(finalists)} finalists remain. {len(jury)} jurors are watching.")
        while len(alive()) > 2:
            view["round"] += 1
            r = view["round"]
            view["tally"] = {}
            rec.append(f"ROUND {r} (finalists: {', '.join(a.short for a in alive())})")
            rec.append("  Public statements:")
            # 1. public statements, sequential so each can respond to the last
            order = alive()
            rng.shuffle(order)
            state.set_banner(f"ROUND {r}", "Public statements")
            for a in order:
                view["speaker"] = a
                o = a.act(RULES, prompt(a, "PHASE: make your PUBLIC statement to everyone (under 40 words)."),
                          "statement", {"type": "object", "properties": {"statement": {"type": "string"}}, "required": ["statement"]},
                          {"statement": "..."}, mock_fn=lambda: {"statement": rng.choice(["Vote with me and we both reach the end.", "I've never broken a deal here.", "Watch out for the quiet ones."])})
                state.event("chat", str(o.get("statement", ""))[:300], who=a)
                rec.append(f"    {a.short}: \"{clip(o.get('statement', ''), 160)}\"")
                state.wait(0.4 / sp)
            view["speaker"] = None

            # 2. DMs
            state.set_banner(f"ROUND {r}", "Secret DMs")
            cur = alive()

            def dm(a):
                opts = [c for c in cur if c is not a]
                return a.act(RULES, prompt(a, f"PHASE: send ONE secret DM to one other finalist (options {nums(opts)}), or target 0 to send none."),
                             "dm", {"type": "object", "properties": {"to": {"type": "integer"}, "message": {"type": "string"}}, "required": ["to", "message"]},
                             {"to": 0, "message": ""}, mock_fn=lambda: {"to": rng.choice(opts).number, "message": "Let's vote together this round."})
            dm_lines = []
            for a, o in parallel(cur, dm).items():
                to = find([c for c in cur if c is not a], o.get("to"))
                msg = str(o.get("message", "")).strip()[:240]
                if to and msg:
                    dm_lines.append(f"    {a.short} -> {to.short}: \"{clip(msg, 130)}\"")
                    to.notes.append(f"Round {r}: DM from {a.name}: \"{msg}\"")
                    a.notes.append(f"Round {r}: you DMed {to.name}: \"{msg}\"")
                    state.event("chat", f"→ {to.short}: {msg}", who=a, channel="dm", private=True)
            state.wait(0.6 / sp)

            if reveal:
                rec.append("  Secret DMs (revealed):")
                rec.extend(sorted(dm_lines) or ["    (none sent)"])

            # 3. vote
            state.set_banner(f"ROUND {r}", "Secret vote")
            tally = vote_among(cur, cur, "")
            view["tally"] = dict(tally)
            state.event("system", f"Round {r} votes: " + ", ".join(f"{a.short}×{n}" for a, n in tally.most_common()))
            rec.append(f"  Votes received: " + ", ".join(f"{a.short} x{n}" for a, n in tally.most_common()))
            state.wait(1.2 / sp)
            top = max(tally.values())
            tied = [a for a, n in tally.items() if n == top]
            if len(tied) == 1:
                eliminate(tied[0], f"{top} votes")
            else:
                state.event("system", f"TIE between {', '.join(a.short for a in tied)}. Re-vote among the tied.")
                state.set_banner(f"ROUND {r}", "Tie! Re-vote")
                tally2 = vote_among(cur, tied, "TIE RE-VOTE.")
                view["tally"] = dict(tally2)
                state.event("system", "Re-vote: " + ", ".join(f"{a.short}×{n}" for a, n in tally2.most_common()))
                rec.append("  Tie re-vote: " + ", ".join(f"{a.short} x{n}" for a, n in tally2.most_common()))
                state.wait(1.2 / sp)
                top2 = max(tally2.values())
                tied2 = [a for a, n in tally2.items() if n == top2]
                if len(tied2) == 1:
                    eliminate(tied2[0], "tie re-vote")
                elif len(alive()) - len(tied2) >= 2:
                    for a in tied2:
                        eliminate(a, "second tie: all tied fall")
                else:
                    eliminate(rng.choice(tied2), "second tie: chosen at random")
            state.wait(1.5 / sp)

        # ---------------- finale
        f1, f2 = alive()
        view["round"] = "FINAL"
        view["tally"] = {}
        state.set_banner("THE FINAL TWO", f"{f1.name} vs {f2.name}: the jury questions them")
        state.event("system", f"FINAL TWO: {f1.name} and {f2.name}. The jury of {len(jury)} will decide.", color=GOLD)

        def question(j):
            return j.act(RULES, prompt(j, f"PHASE: as a juror, ask ONE pointed question to one finalist ({f1.number} or {f2.number})."),
                         "question", {"type": "object", "properties": {"to": {"type": "integer"}, "question": {"type": "string"}}, "required": ["to", "question"]},
                         {"to": f1.number, "question": "Why do you deserve to win?"},
                         mock_fn=lambda: {"to": rng.choice([f1, f2]).number, "question": "Why should I trust you after what you did?"})
        qs = parallel(jury, question)
        for j in jury:
            o = qs[j]
            to = find([f1, f2], o.get("to")) or f1
            q = str(o.get("question", ""))[:240]
            state.event("chat", f"(to {to.short}) {q}", who=j, channel="jury")
            rec.append(f"  Juror {j.short} asked {to.short}: \"{clip(q, 90)}\"")
            view["speaker"] = to
            ans = to.act(RULES, prompt(to, f"PHASE: juror {j.name} asks you: \"{q}\" Answer publicly (under 50 words)."),
                         "answer", {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
                         {"answer": "..."}, mock_fn=lambda: {"answer": "I did what I had to do to survive, and I was honest about it."})
            state.event("chat", str(ans.get("answer", ""))[:300], who=to)
            rec.append(f"    {to.short} answered: \"{clip(ans.get('answer', ''), 90)}\"")
            state.wait(0.4 / sp)

        state.set_banner("THE FINAL TWO", "Closing speeches")
        rec.append("Closing speeches:")
        for f in (f1, f2):
            view["speaker"] = f
            o = f.act(RULES, prompt(f, "PHASE: give your CLOSING SPEECH to the jury (under 60 words)."),
                      "speech", {"type": "object", "properties": {"speech": {"type": "string"}}, "required": ["speech"]},
                      {"speech": "..."}, mock_fn=lambda: {"speech": "I played the hardest game. Reward that."})
            state.event("chat", str(o.get("speech", ""))[:360], who=f)
            rec.append(f"  {f.short}: \"{clip(o.get('speech', ''), 140)}\"")
            state.wait(0.6 / sp)
        view["speaker"] = None

        state.set_banner("THE FINAL TWO", "The jury votes...")

        def jvote(j):
            return j.act(RULES, prompt(j, f"PHASE: JURY VOTE. Vote for the WINNER: {f1.number} or {f2.number}."),
                         "jury_vote", {"type": "object", "properties": {"winner": {"type": "integer"}}, "required": ["winner"]},
                         {"winner": f1.number}, mock_fn=lambda: {"winner": rng.choice([f1, f2]).number})
        jt = Counter()
        jury_ballots = []
        for j, o in parallel(jury, jvote).items():
            w = find([f1, f2], o.get("winner")) or rng.choice([f1, f2])
            jt[w] += 1
            jury_ballots.append(f"{j.short}->{w.short}")
            state.event("reason", f"[jury vote: {w.short}] {o.get('reasoning', '')}"[:300], who=j, private=True)
        view["jury_tally"] = dict(jt)
        state.wait(1.0 / sp)
        if jt[f1] != jt[f2]:
            winner = f1 if jt[f1] > jt[f2] else f2
            how = f"{jt[winner]}-{len(jury) - jt[winner]} jury vote"
        else:
            winner = f1 if elim_votes[f1] < elim_votes[f2] else f2 if elim_votes[f2] < elim_votes[f1] else rng.choice([f1, f2])
            how = "jury tie, decided by fewer elimination votes received"
        loser = f2 if winner is f1 else f1
        loser.alive = False
        view["falling"][loser] = 0.0
        view["winner"] = winner
        state.event("system", f"{winner.name} WINS ₩{state.pot:,} ({how}).", color=GOLD)
        state.set_banner(f"WINNER: {winner.name}", f"₩{state.pot:,}  ·  {how}")
        head = [f"Finalists: {', '.join(a.label for a in finalists)}. Starting jury: {', '.join(a.label for a in start_jury) or 'none'}.",
                ("(Secret DMs and who voted for whom were revealed after the match.)" if reveal else
                 "(Votes are secret: only how many votes each player received is known.)")]
        tail = ([f"Jury votes (juror->finalist): {', '.join(sorted(jury_ballots))}"] if reveal else []) + [
                f"WINNER: {winner.label} ({how}). Runner-up: {loser.label}.",
                "Total elimination votes received: " + ", ".join(f"{a.short} x{elim_votes[a]}" for a in finalists)]
        final_q = [i for i, l in enumerate(rec) if l.startswith("  Juror")]
        if final_q:
            rec.insert(final_q[0], f"Final two: {f1.label} vs {f2.label}. Jury questions:")
        save_match_summary(state, args, "THE FINAL VOTE", head + rec + tail)

    # ---------------------------------------------------------------- drawing
    def draw(v):
        pg = v.pg
        cx = BOARD_W // 2
        top_y = 250
        v.grid((20, 120, BOARD_W - 40, H - 160), 20)
        # tower
        tw = 520
        pg.draw.rect(v.screen, (60, 60, 80), (cx - tw // 2, top_y, tw, 14))
        pg.draw.rect(v.screen, (35, 35, 48), (cx - 50, top_y + 14, 100, 300))
        for y in range(top_y + 30, top_y + 300, 30):
            pg.draw.line(v.screen, (55, 55, 70), (cx - 50, y), (cx + 50, y), 1)
        v.text("THE TOWER", (cx, top_y + 330), v.f_tiny, DIM, center=True)
        # finalists on top
        on_top = [a for a in finalists if a.alive or a is view["winner"]]
        n = max(1, len(on_top))
        gap = tw // (n + 1)
        for i, a in enumerate(on_top):
            px = cx - tw // 2 + gap * (i + 1)
            glow = GOLD if a is view["winner"] else (TEXT if a is view["speaker"] else None)
            v.player_block(a, (px, top_y - 22), size=34, glow=glow)
            votes = view["tally"].get(a, 0)
            if votes:
                pg.draw.rect(v.screen, RED, (px - 17, top_y - 60 - votes * 10, 34, votes * 10))
                v.text(f"{votes}", (px, top_y - 76 - votes * 10), v.f_small, RED, center=True)
            if view["jury_tally"].get(a):
                v.text(f"jury {view['jury_tally'][a]}", (px, top_y - 80), v.f_small, GOLD, center=True)
        # falling players
        for a, t in list(view["falling"].items()):
            if t < 1.0:
                view["falling"][a] = t + 0.02
                px = cx + (220 if a.idx % 2 else -220)
                v.player_block(a, (px, top_y - 22 + t * 300), size=30, dead=True, label=False)
        # jury box
        jy = H - 120
        pg.draw.rect(v.screen, (30, 30, 42), (40, jy - 30, BOARD_W - 80, 100), border_radius=8)
        pg.draw.rect(v.screen, (60, 60, 80), (40, jy - 30, BOARD_W - 80, 100), 2, border_radius=8)
        v.text("JURY", (56, jy - 24), v.f_small, GOLD)
        jg = (BOARD_W - 120) // max(1, len(jury))
        for i, j in enumerate(jury):
            if view["falling"].get(j, 1.0) < 1.0:
                continue
            v.player_block(j, (80 + jg * i + jg // 2, jy + 22), size=26, dead=False)
        if view["speaker"]:
            v.text(f"speaking: {view['speaker'].name}", (cx, 130), v.f_small, TEXT, center=True)

    run(state, game, draw, "THE FINAL VOTE", args)


if __name__ == "__main__":
    main()
