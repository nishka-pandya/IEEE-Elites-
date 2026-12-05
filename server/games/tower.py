"""Phase: The Tower (Final Vote). Survivors vote each other out; everyone eliminated earlier is the jury."""
from __future__ import annotations

from collections import Counter

from ..ctx import Ctx, clamp_int
from ..records import clip

RULES = """THE TOWER (final vote).
- The finalists stand on top of the tower. Each round: (1) every finalist makes one PUBLIC statement, in random order;
  (2) every finalist may send ONE secret direct message (DM) to one other finalist;
  (3) everyone secretly votes for one OTHER finalist to vote out. Most votes is eliminated and joins the jury.
- Tie: one re-vote limited to the tied players. A second tie eliminates all tied players (unless fewer than 2 would remain; then one tied player at random).
- When 2 finalists remain: each juror asks one question to one finalist, both finalists answer, both give a closing speech,
  then the JURY (every player eliminated during the tournament) votes for the WINNER, who takes the entire prize pot.
- Jurors remember everything from every phase. Breaking alliances may get you to the final two, but the jury decides who wins."""


async def play(ctx: Ctx, finalists: list, jury: list) -> tuple[list[str], object]:
    rng, ui = ctx.rng, ctx.ui
    jury = list(jury)
    start_jury = list(jury)
    elim_votes = Counter()
    rec = []
    st = {"round": 0, "tally": {}, "speaker": None, "winner": None, "jury_tally": {}, "falling": []}

    def alive():
        return [a for a in finalists if a.alive]

    def find(xs, n):
        n = clamp_int(n, 0, 9999, -1)
        return next((a for a in xs if a.number == n), None)

    def push_view():
        ui.set_view({"type": "tower", "round": st["round"], "finalists": [a.id for a in finalists],
                     "alive": {a.id: a.alive for a in finalists}, "jury": [a.id for a in jury],
                     "tally": st["tally"], "speaker": st["speaker"], "winner": st["winner"],
                     "jury_tally": st["jury_tally"], "falling": st["falling"]})

    def prompt(me, phase):
        role = "a FINALIST on the tower" if me.alive else "a JUROR (eliminated; you decide the winner at the end)"
        public = [e for e in ui.feed if e.get("phase") == "tower" and not e["private"] and e["channel"] == "public"]
        log = "\n".join(f"- {('Player ' + ctx.agents[e['who']].short + ': ') if e['who'] else ''}{e['text']}" for e in public[-40:])
        return (f"You are {role}.\nFinalists still on the tower: {', '.join(a.name for a in alive())}.\n"
                f"Jury: {', '.join(a.name for a in jury) or '(none yet)'}.\nPrize pot: ₩{ctx.pot:,}. Round {st['round']}.\n"
                f"Elimination votes received so far: {dict((a.short, elim_votes[a]) for a in finalists)}\n\n"
                f"WHAT HAS BEEN SAID ON THE TOWER:\n{log or '(nothing yet)'}\n\n{phase}")

    async def vote_among(voters, candidates, label):
        async def ask(a):
            opts = [c for c in candidates if c is not a]
            return await ctx.ask(a, RULES, prompt(a, f"PHASE: {label} Secretly vote for ONE player to vote out. Options: {[c.number for c in opts]}."),
                                 "vote", {"type": "object", "properties": {"target": {"type": "integer"}}, "required": ["target"]},
                                 {"target": opts[0].number}, mock={"target": rng.choice(opts).number})
        tally, ballots = Counter(), []
        for a, o in (await ctx.ask_many(voters, ask)).items():
            opts = [c for c in candidates if c is not a]
            tgt = find(opts, o.get("target")) or rng.choice(opts)
            tally[tgt] += 1
            elim_votes[tgt] += 1
            ballots.append(f"{a.short}->{tgt.short}")
            a.notes.append(f"Tower round {st['round']}: you voted to eliminate {tgt.name}.")
            ctx.confess(a, f"[votes {tgt.short}]", o)
        if ctx.reveal:
            rec.append(f"  {'Re-vote' if label else 'Votes'} (voter->target): " + ", ".join(sorted(ballots)))
        return tally

    def eliminate(a, why):
        rec.append(f"  -> {a.label} voted out ({why}).")
        ctx.eliminate(a)
        st["falling"].append(a.id)
        jury.append(a)
        ui.event("system", f"{a.name} is voted off the tower ({why}) and joins the jury.", color="#eb3c3c")

    ui.set_header(title="THE TOWER", banner=f"{len(finalists)} finalists", sub=f"{len(jury)} jurors watch from below")
    ui.event("system", f"{len(finalists)} finalists climb the tower. {len(jury)} jurors are watching.")
    push_view()
    await ctx.wait(1.5)

    while len(alive()) > 2:
        st["round"] += 1
        r = st["round"]
        st["tally"] = {}
        rec.append(f"ROUND {r} (finalists: {', '.join(a.short for a in alive())})")
        rec.append("  Public statements:")
        order = alive()
        rng.shuffle(order)
        ui.set_header(banner=f"ROUND {r}", sub="Public statements")
        for a in order:
            st["speaker"] = a.id
            push_view()
            o = await ctx.ask(a, RULES, prompt(a, "PHASE: make your PUBLIC statement to everyone (under 40 words)."),
                              "statement", {"type": "object", "properties": {"statement": {"type": "string"}}, "required": ["statement"]},
                              {"statement": "..."}, mock={"statement": rng.choice(["Vote with me and we both reach the end.", "I've never broken a deal here.", "Watch out for the quiet ones."])})
            ui.event("chat", str(o.get("statement", ""))[:300], who=a)
            rec.append(f"    {a.short}: \"{clip(o.get('statement', ''), 160)}\"")
            await ctx.wait(0.4)
        st["speaker"] = None
        push_view()

        ui.set_header(sub="Secret DMs")
        cur = alive()

        async def dm(a):
            opts = [c for c in cur if c is not a]
            return await ctx.ask(a, RULES, prompt(a, f"PHASE: send ONE secret DM to one other finalist (options {[c.number for c in opts]}), or target 0 to send none."),
                                 "dm", {"type": "object", "properties": {"to": {"type": "integer"}, "message": {"type": "string"}}, "required": ["to", "message"]},
                                 {"to": 0, "message": ""}, mock={"to": rng.choice(opts).number, "message": "Let's vote together this round."})
        dm_lines = []
        for a, o in (await ctx.ask_many(cur, dm)).items():
            to = find([c for c in cur if c is not a], o.get("to"))
            msg = str(o.get("message", "")).strip()[:240]
            if to and msg:
                dm_lines.append(f"    {a.short} -> {to.short}: \"{clip(msg, 130)}\"")
                to.notes.append(f"Tower round {r}: DM from {a.name}: \"{msg}\"")
                a.notes.append(f"Tower round {r}: you DMed {to.name}: \"{msg}\"")
                ui.event("chat", f"→ {to.short}: {msg}", who=a, channel="dm", private=True)
        if ctx.reveal:
            rec.append("  Secret DMs (revealed):")
            rec.extend(sorted(dm_lines) or ["    (none sent)"])
        await ctx.wait(0.6)

        ui.set_header(sub="Secret vote")
        tally = await vote_among(cur, cur, "")
        st["tally"] = {a.id: n for a, n in tally.items()}
        ui.event("system", f"Round {r} votes: " + ", ".join(f"{a.short}×{n}" for a, n in tally.most_common()))
        rec.append("  Votes received: " + ", ".join(f"{a.short} x{n}" for a, n in tally.most_common()))
        push_view()
        await ctx.wait(1.2)
        top = max(tally.values())
        tied = [a for a, n in tally.items() if n == top]
        if len(tied) == 1:
            eliminate(tied[0], f"{top} votes")
        else:
            ui.event("system", f"TIE between {', '.join(a.short for a in tied)}. Re-vote among the tied.")
            ui.set_header(sub="Tie! Re-vote")
            tally2 = await vote_among(cur, tied, "TIE RE-VOTE.")
            st["tally"] = {a.id: n for a, n in tally2.items()}
            ui.event("system", "Re-vote: " + ", ".join(f"{a.short}×{n}" for a, n in tally2.most_common()))
            rec.append("  Tie re-vote: " + ", ".join(f"{a.short} x{n}" for a, n in tally2.most_common()))
            push_view()
            await ctx.wait(1.2)
            top2 = max(tally2.values())
            tied2 = [a for a, n in tally2.items() if n == top2]
            if len(tied2) == 1:
                eliminate(tied2[0], "tie re-vote")
            elif len(alive()) - len(tied2) >= 2:
                for a in tied2:
                    eliminate(a, "second tie: all tied fall")
            else:
                eliminate(rng.choice(tied2), "second tie: chosen at random")
        push_view()
        await ctx.wait(1.5)

    f1, f2 = alive()
    st["round"], st["tally"] = "FINAL", {}
    ui.set_header(banner="THE FINAL TWO", sub=f"{f1.name} vs {f2.name}")
    ui.event("system", f"FINAL TWO: {f1.name} and {f2.name}. The jury of {len(jury)} will decide.", color="#f5c846")
    push_view()
    if jury:
        rec.append(f"Final two: {f1.label} vs {f2.label}. Jury questions:")

        async def question(j):
            return await ctx.ask(j, RULES, prompt(j, f"PHASE: as a juror, ask ONE pointed question to one finalist ({f1.number} or {f2.number})."),
                                 "question", {"type": "object", "properties": {"to": {"type": "integer"}, "question": {"type": "string"}}, "required": ["to", "question"]},
                                 {"to": f1.number, "question": "Why do you deserve to win?"},
                                 mock={"to": rng.choice([f1, f2]).number, "question": "Why should I trust you after what you did?"})
        qs = await ctx.ask_many(jury, question)
        for j in jury:
            o = qs[j]
            to = find([f1, f2], o.get("to")) or f1
            q = str(o.get("question", ""))[:240]
            ui.event("chat", f"(to {to.short}) {q}", who=j, channel="jury")
            rec.append(f"  Juror {j.short} asked {to.short}: \"{clip(q, 90)}\"")
            st["speaker"] = to.id
            push_view()
            ans = await ctx.ask(to, RULES, prompt(to, f"PHASE: juror {j.name} asks you: \"{q}\" Answer publicly (under 50 words)."),
                                "answer", {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
                                {"answer": "..."}, mock={"answer": "I did what I had to do to survive, and I was honest about it."})
            ui.event("chat", str(ans.get("answer", ""))[:300], who=to)
            rec.append(f"    {to.short} answered: \"{clip(ans.get('answer', ''), 90)}\"")
            await ctx.wait(0.4)

    ui.set_header(sub="Closing speeches")
    rec.append("Closing speeches:")
    for f in (f1, f2):
        st["speaker"] = f.id
        push_view()
        o = await ctx.ask(f, RULES, prompt(f, "PHASE: give your CLOSING SPEECH to the jury (under 60 words)."),
                          "speech", {"type": "object", "properties": {"speech": {"type": "string"}}, "required": ["speech"]},
                          {"speech": "..."}, mock={"speech": "I played the hardest game. Reward that."})
        ui.event("chat", str(o.get("speech", ""))[:360], who=f)
        rec.append(f"  {f.short}: \"{clip(o.get('speech', ''), 140)}\"")
        await ctx.wait(0.6)
    st["speaker"] = None
    push_view()

    jt, jury_ballots = Counter(), []
    if jury:
        ui.set_header(sub="The jury votes...")

        async def jvote(j):
            return await ctx.ask(j, RULES, prompt(j, f"PHASE: JURY VOTE. Vote for the WINNER: {f1.number} or {f2.number}."),
                                 "jury_vote", {"type": "object", "properties": {"winner": {"type": "integer"}}, "required": ["winner"]},
                                 {"winner": f1.number}, mock={"winner": rng.choice([f1, f2]).number})
        for j, o in (await ctx.ask_many(jury, jvote)).items():
            w = find([f1, f2], o.get("winner")) or rng.choice([f1, f2])
            jt[w] += 1
            jury_ballots.append(f"{j.short}->{w.short}")
            ctx.confess(j, f"[jury vote: {w.short}]", o)
    st["jury_tally"] = {a.id: n for a, n in jt.items()}
    push_view()
    await ctx.wait(1.0)
    if jt[f1] != jt[f2]:
        winner = f1 if jt[f1] > jt[f2] else f2
        how = f"{jt[winner]}-{len(jury) - jt[winner]} jury vote"
    else:
        winner = (f1 if elim_votes[f1] < elim_votes[f2] else f2 if elim_votes[f2] < elim_votes[f1] else rng.choice([f1, f2]))
        how = ("jury tie" if jury else "no jury") + ", decided by fewer elimination votes received"
    loser = f2 if winner is f1 else f1
    ctx.eliminate(loser)
    loser.status = "runner-up"
    winner.status = "winner"
    st["winner"] = winner.id
    ui.event("system", f"{winner.name} WINS ₩{ctx.pot:,} ({how}).", color="#f5c846")
    ui.set_header(banner=f"WINNER: {winner.name}", sub=f"₩{ctx.pot:,}  ·  {how}")
    ctx.push_roster()
    push_view()

    head = [f"Finalists: {', '.join(a.label for a in finalists)}. Jury at the start: {', '.join(a.label for a in start_jury) or 'none'}.",
            ("(Secret DMs and who voted for whom were revealed after the phase.)" if ctx.reveal else
             "(Votes are secret: only how many votes each player received is known.)")]
    tail = ([f"Jury votes (juror->finalist): {', '.join(sorted(jury_ballots))}"] if ctx.reveal and jury_ballots else []) + [
        f"WINNER: {winner.label} ({how}). Runner-up: {loser.label}.",
        "Total elimination votes received: " + ", ".join(f"{a.short} x{elim_votes[a]}" for a in finalists)]
    return head + rec + tail, winner
