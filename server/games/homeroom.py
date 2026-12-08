"""Phase: Homeroom. Runs the homeroom team's code (server/homeroom/*) inside the tournament.

Their modules do the rules (map, movement, alliances, groups, marks, mingle).
This adapter:
  - builds their `world` from the tournament's agents (same agents, frozen traits / 10),
  - routes every LLM call to the right agent PROCESS (remote_llm below),
  - restores memory from the previous homeroom (groups, marks, mingle log) and saves it after,
  - streams the map to the spectator UI and writes the turn-by-turn record.
"""
from __future__ import annotations

import inspect
import json
import os
import sys

_HR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "homeroom")
if _HR not in sys.path:
    sys.path.insert(0, _HR)          # their modules import each other by flat name (e.g. `import movement`)

import map_grid                      # noqa: E402  (homeroom team, Person A)
import movement                      # noqa: E402
import personality                   # noqa: E402  (homeroom team, Person B)
import social_tools                  # noqa: E402
import turn_log                      # noqa: E402

from ..ctx import Ctx                # noqa: E402
from ..records import clip           # noqa: E402
from ..traits import COMM_TRAITS, PERSONALITY_TRAITS  # noqa: E402

TOOL_NAMES = list(personality.TOOLS)

HOMEROOM_SUFFIX = (
    "\n\nYou are a player in a turn-based strategy game show played between AI agents; this Homeroom happens "
    "between challenges. Players identified as 'p' + number (e.g. p218) are the same players as 'Player 218' in "
    "the tournament record. Give your answer by calling the provided tool: put what the instructions call your "
    "reply into the tool's fields. In the `confessional` field, say one or two short in-character lines to the "
    "show's confession camera (other players never see it)."
)
# REVEAL_SUFFIX = ("\n- POST-PHASE REVEAL: when this homeroom ends, a record of everyone's actions, including private "
#                 "chats and alliance proposals, is published to all players. Your reputation follows you.")

REVEAL_SUFFIX = ("\n- PRIVACY: Private chats, who proposed or accepted alliances, and personal marks are NEVER published "
                 "to uninvolved players. Only objective actions, current group rosters, and your own conversations are known.")

KIND_TOOLS = {
    "actions": ("choose_actions", {
        "type": "object",
        "properties": {"actions": {"type": "array", "maxItems": 2, "description": "0-2 actions for this round, in order",
                                   "items": {"type": "object", "properties": {
                                       "tool": {"type": "string", "enum": TOOL_NAMES},
                                       "args": {"type": "object", "description": "the tool's arguments by name"}},
                                       "required": ["tool", "args"]}}},
        "required": ["actions"]}),
    "spawn": ("choose_spawn", {
        "type": "object",
        "properties": {"declared": {"type": "integer", "description": "spot number you announce publicly"},
                       "actual": {"type": "integer", "description": "spot number where you really spawn"},
                       "reason": {"type": "string"}},
        "required": ["declared", "actual", "reason"]}),
    "mingle": ("say", {
        "type": "object",
        "properties": {"message": {"type": "string", "description": "your next line in the conversation (max 40 words)"}},
        "required": ["message"]}),
}


def _extend_spawns(world, n):
    """Their map has 8 spawn spots; add free floor tiles if more agents are present."""
    spots = dict(world["spawn_spots"])          # copy: never mutate their module constant
    used = set(spots.values())
    floor = [(x, y) for y in range(world["height"]) for x in range(world["width"])
             if map_grid.get_room(world, (x, y)) != "wall" and (x, y) not in used]
    floor.sort(key=lambda p: (p[1] % 3, p[0] % 3, p))      # spread them out a bit
    k = max(spots) + 1
    while len(spots) < n and floor:
        spots[k] = floor.pop(0)
        k += 1
    world["spawn_spots"] = spots


async def play(ctx: Ctx, players: list, label: str, rounds: int = 5) -> list[str]:
    ui, rng = ctx.ui, ctx.rng
    ids = {a.id: a for a in players}

    # ---------------------------------------------------------------- world (their format)
    groups = {}
    for gid, g in (ctx.groups or {}).items():           # groups survive between homerooms (minus eliminated)
        members = [m for m in g["members"] if m in ids]
        if len(members) >= 2:
            groups[gid] = {**g, "members": members}
    world = map_grid.init_world(seed=rng.randrange(1_000_000), previous_log={"groups": groups})
    world["max_rounds"] = rounds
    world["next_group_id"] = 1 + max([int(g[1:]) for g in groups if g[1:].isdigit()] or [0])
    # history = ctx.records.history_text()
    world["past_summaries"] = {}
    for a in players:
        if not hasattr(a, "initial_traits"):
            a.initial_traits = dict(a.traits)
        sliders = {t: a.traits[t] / 10 for t in PERSONALITY_TRAITS}
        comm = {t: a.traits[t] / 10 for t in COMM_TRAITS}
        rec = personality.make_agent(a.id, a.nickname, sliders, comm)
        rec["marks"] = json.loads(json.dumps(a.marks))            # private memory carries over
        rec["mingle_log"] = json.loads(json.dumps(a.mingle_log))
        world["agents"][a.id] = rec
        agent_hist = ctx.records.history_text(a.id)
        notes = ("\n\nYour private notes:\n" + "\n".join(a.notes[-10:])) if a.notes else ""
        # world["past_summaries"][a.id] = (("Tournament record so far (every player has read it):\n" + history) if history
        #                                  else "") + notes
        world["past_summaries"][a.id] = (("Your known record so far (public outcomes + your own private interactions):\n" + agent_hist) if agent_hist
                                         else "") + notes
    _extend_spawns(world, len(players))

    seq = {"mingle": 0}
    last = {"mingle": None, "actor": None}

    def push_view():
        ui.set_view({
            "type": "homeroom", "label": label, "round": world["round"], "max_rounds": rounds,
            "grid": ["".join(r) for r in world["grid"]],
            "agents": [{"id": aid, "pos": list(r["pos"]) if r.get("pos") else None, "room": r.get("room")}
                       for aid, r in world["agents"].items()],
            "groups": [{"id": g["id"], "members": g["members"]} for g in world.get("groups", {}).values()],
            "spawn_spots": {str(k): list(v) for k, v in world["spawn_spots"].items()},
            "mingle": last["mingle"], "mingle_seq": seq["mingle"], "actor": last["actor"],
        })

    # ---------------------------------------------------------------- remote LLM: one call = one agent process
    def mock_for(kind, aid):
        if kind == "spawn":
            n = rng.choice(list(world["spawn_spots"]))
            return {"declared": n if rng.random() < 0.7 else rng.choice(list(world["spawn_spots"])), "actual": n,
                    "reason": "Feels right."}
        if kind == "mingle":
            return {"message": rng.choice(["Hey. What's your plan for the next game?", "I could use a reliable ally.",
                                           "I saw what you did last round.", "Let's keep this between us.",
                                           "Sure, I'm in if you are.", "Hmm, not sure I trust you yet."])}
        me = world["agents"][aid]
        if me.get("pos") is None:
            return {"actions": []}
        acts = []
        pending = [p for p in world.get("proposals", {}).values()
                   if p.get("to") == aid and p.get("status") == "pending" and p.get("round", 0) <= world["round"]]
        if pending:
            acts.append({"tool": "respond_to_alliance", "args": {"proposal_id": pending[0]["id"],
                                                                 "response": rng.choice(["accept", "accept", "reject"])}})
        near = [o["id"] for o in movement.get_visible_agents(world, aid) if movement.in_interaction_range(world, aid, o["id"])]
        if near and rng.random() < 0.5:
            t = rng.choice(near)
            if me.get("mingle_slots", 0) > 0 and rng.random() < 0.5:
                acts.append({"tool": "mingle", "args": {"target_id": t, "opening_message": "Hey, got a minute?"}})
            elif not social_tools._find_group(world, aid):
                acts.append({"tool": "propose_alliance", "args": {"target_id": t, "terms": "Watch each other's backs in the next game."}})
            else:
                g = social_tools._find_group(world, aid)
                acts.append({"tool": "invite_to_group", "args": {"group_id": g["id"], "target_id": t}})
        acts.append({"tool": "move", "args": {"direction": rng.choice(movement.get_valid_moves(world, aid))}})
        return {"actions": acts[:2]}

    async def remote_llm(system, user, kind=None, agent_id=None):
        a = ids[agent_id]
        tool, schema = KIND_TOOLS[kind]
        default = {"actions": []} if kind == "actions" else ({"message": ""} if kind == "mingle" else
                                                             {"declared": 0, "actual": 0, "reason": ""})
        out = await ctx.ask(a, "", user, tool, schema, default, mock=mock_for(kind, agent_id), kind=f"homeroom {kind}",
                            system=system + HOMEROOM_SUFFIX + (REVEAL_SUFFIX if ctx.reveal else ""))
        if kind != "mingle":
            ctx.confess(a, f"[{kind}]", out)
        if kind == "mingle":
            return str(out.get("message", ""))
        if kind == "spawn":
            return json.dumps({k: out.get(k) for k in ("declared", "actual", "reason")})
        return json.dumps(out.get("actions", []))

    personality.set_llm(remote_llm)

    # ---------------------------------------------------------------- their tools, made crash-proof and async
    def safe_tool(name, fn):
        allowed = set(inspect.signature(fn).parameters) - {"world", "caller_id", "llm"}

        async def run(world_, agent_id, **args):
            clean = {k: v for k, v in args.items() if k in allowed}
            try:
                result = fn(world_, agent_id, **clean)
                if inspect.isawaitable(result):
                    result = await result
            except Exception as exc:
                return {"ok": False, "success": False, "error": f"{name} failed: {exc}"}
            if isinstance(result, dict):
                result.setdefault("success", result.get("ok", False))
            return result
        return run

    registry = {n: safe_tool(n, f) for n, f in {
        "mingle": social_tools.mingle, "propose_alliance": social_tools.propose_alliance,
        "respond_to_alliance": social_tools.respond_to_alliance, "invite_to_group": social_tools.invite_to_group,
        "leave_group": social_tools.leave_group, "mark_agent": social_tools.mark_agent}.items()}

    # ---------------------------------------------------------------- record helpers
    rec_lines = []
    private_by_agent = {aid: [] for aid in ids}

    def describe(event):
        a = ids[event["actor"]]
        args, res = event["args"], event["result"] if isinstance(event["result"], dict) else {}
        ok = res.get("ok", res.get("success", False))
        tool = event["tool"]
        tgt = args.get("target_id")
        tgt_s = ids[tgt].short if tgt in ids else (tgt or "")
        if tool == "move":
            d = f"moves {args.get('direction', 'stay')}" + ("" if ok else " (blocked)")
        elif tool == "mingle":
            d = f"chats privately with {tgt_s}" + ("" if ok else f" (failed: {res.get('error')})")
        elif tool == "propose_alliance":
            d = f"proposes an alliance to {tgt_s}: \"{clip(args.get('terms', ''), 100)}\"" + (f" ({res.get('proposal_id')})" if ok else f" (failed: {res.get('error')})")
        elif tool == "respond_to_alliance":
            d = f"answers {args.get('proposal_id')}: {args.get('response')}" + (f" -> group {res['group_id']}" if ok and res.get("group_id") else "") + ("" if ok else f" (failed: {res.get('error')})")
        elif tool == "invite_to_group":
            d = f"invites {tgt_s} to {args.get('group_id')}" + ("" if ok else f" (failed: {res.get('error')})")
        elif tool == "leave_group":
            d = f"leaves {args.get('group_id')}" + (" (group dissolved)" if res.get("dissolved") else "") + ("" if ok else f" (failed: {res.get('error')})")
        elif tool == "mark_agent":
            d = "makes a private note about someone"
        else:
            d = f"{tool} ({'ok' if ok else 'failed'})"
        return a, d, ok, res

    async def on_event(event):
        a, d, ok, res = describe(event)
        last["actor"] = a.id
        tool = event["tool"]
        if tool == "mingle" and ok:
            seq["mingle"] += 1
            last["mingle"] = [a.id, event["args"].get("target_id")]
            for turn in res.get("transcript", []):
                spk = ids.get(turn["speaker"])
                ui.event("chat", turn["text"], who=spk, channel="mingle", private=True)
        elif tool == "mark_agent" and ok:
            t = ids.get(event["args"].get("target_id"))
            ui.event("chat", f"marks {t.short if t else '?'} as {event['args'].get('stance')}: {event['args'].get('reason', '')}",
                     who=a, channel="note", private=True)
        elif tool in ("propose_alliance", "respond_to_alliance", "invite_to_group"):
            ui.event("chat", d, who=a, channel="alliance", private=True)
            if tool == "respond_to_alliance" and ok and res.get("group_id"):
                g = world["groups"].get(res["group_id"])
                if g:
                    roster_msg = f"Group {g['id']} members: {', '.join(ids[m].short for m in g['members'] if m in ids)}"
                    ui.event("system", roster_msg, color="#f5c846")
                    rec_lines.append(f"  [Public Roster] {roster_msg}")
        elif tool == "leave_group" and ok:
            ui.event("system", f"{a.name} left group {event['args'].get('group_id')}.", color="#f5c846")
            rec_lines.append(f"  [Public Roster] {a.short} is no longer in group {event['args'].get('group_id')}.")

        tgt_id = event["args"].get("target_id")
        if tool in ("mingle", "propose_alliance", "respond_to_alliance", "invite_to_group", "leave_group"):
            line = f"  {a.short}: {d}"
            if tool == "mingle" and ok:
                line += " | " + " / ".join(f"{ids[t['speaker']].short}: \"{clip(t['text'], 90)}\"" for t in res.get("transcript", []) if t["speaker"] in ids)
            private_by_agent[a.id].append(line)
            if tgt_id in private_by_agent:
                private_by_agent[tgt_id].append(line)
            if tool == "respond_to_alliance" and ok and res.get("proposal_id"):
                prop = world.get("proposals", {}).get(res["proposal_id"], {})
                if prop.get("from") in private_by_agent:
                    private_by_agent[prop["from"]].append(line)
        elif tool == "mark_agent" and ok:
            t = ids.get(tgt_id)
            private_by_agent[a.id].append(f"  [Your Guess] Marked {t.short if t else '?'} as {event['args'].get('stance')}: {event['args'].get('reason', '')}")
        elif tool == 'move':
            rec_lines.append(f"  {a.short}: {d}")
        if ok and tool in ("respond_to_alliance", "leave_group", "invite_to_group"):
            ctx.alliances.update_groups(world.get("groups", {}), rnd=world.get("round"))     # Alliances tab
        elif ok and tool == "mark_agent":
            ctx.alliances.update_marks({aid: r.get("marks", {}) for aid, r in world["agents"].items()})
        push_view()
        await ctx.wait(0.25)

    if ctx.groups:                      # groups carried in from the previous homeroom (minus eliminated players)
        ctx.alliances.update_groups(groups, rnd=0)

    # ---------------------------------------------------------------- spawn phase
    ui.set_header(title=label, banner="Spawn: declare a spot, then pick one", sub="Lounge (open, crowded) · Kitchen (small, quiet)")
    ui.event("system", f"{label}: {len(players)} players enter. Each announces a spawn spot publicly, then secretly picks one.")
    if groups:
        ui.event("system", "Groups from before: " + "; ".join(f"{g['id']}: {', '.join(ids[m].short for m in g['members'])}" for g in groups.values()))
    push_view()
    order = list(ids)
    rng.shuffle(order)
    declarations, commits = {}, {}
    world["declarations"] = declarations
    
    # Waiting Room Huddle: existing allies coordinate spawn spots privately first
    huddle_notes = {aid: [] for aid in ids}
    for g in groups.values():
        g_members = [m for m in g["members"] if m in ids]
        if len(g_members) >= 2:
            for mid in g_members:
                msg_out = await ctx.ask(
                    ids[mid], "", f"Waiting Room Huddle with your group ({', '.join(ids[m].short for m in g_members)}). "
                    f"Available spawn spots: {list(world['spawn_spots'].keys())}. Tell your allies which spot you intend to pick (or say you are going solo).",
                    "say", KIND_TOOLS["mingle"][1], {"message": "Let's coordinate spawns."},
                    mock={"message": f"I'm thinking spot #{rng.choice(list(world['spawn_spots']))}."},
                    kind="homeroom huddle", system=HOMEROOM_SUFFIX
                )
                txt = clip(msg_out.get("message", ""), 120)
                if txt:
                    ui.event("chat", f"[Huddle] {txt}", who=ids[mid], channel="alliance", private=True)
                    for ally in g_members:
                        huddle_notes[ally].append(f"  [Alliance Huddle] {ids[mid].short}: \"{txt}\"")
                        private_by_agent[ally].append(f"  [Alliance Huddle] {ids[mid].short}: \"{txt}\"")

    for aid in order:
        if huddle_notes[aid]:
            world["past_summaries"][aid] += "\n\nRecent Alliance Huddle:\n" + "\n".join(huddle_notes[aid])
        declared, actual = await personality.choose_spawn(world, aid)
        declarations[aid], commits[aid] = declared, actual
        ui.event("chat", f"announces spawn spot #{declared}", who=ids[aid])

    spawn_events = map_grid.resolve_spawns(world, declarations, commits)
    spawn_lines = []
    for e in spawn_events:
        a = ids[e["actor"]]
        my_group = social_tools._find_group(world, a.id)
        allies = [m for m in (my_group["members"] if my_group else []) if m != a.id and m in ids]
        lied = (declarations[a.id] != commits[a.id]) and len(allies) > 0
        bumped = commits[a.id] != e["actual_spot"]
        note = (f" (BETRAYED allies {', '.join(ids[x].short for x in allies)} on spawn spot!)" if lied else "") + (" (moved off a taken spot)" if bumped else "")
        spawn_lines.append(f"  {a.short}: declared #{e['declared_spot']}, spawned at #{e['actual_spot']} ({e['room']}){note}")
        if lied:
            ui.event("system", f"{a.name} betrayed {', '.join(ids[x].short for x in allies)}: promised #{declarations[a.id]} but went to #{commits[a.id]}.", color="#ed1b76")
            for ally in allies:
                private_by_agent[ally].append(f"  [BETRAYAL] {a.short} promised spawn #{declarations[a.id]} before homeroom, then secretly spawned at #{commits[a.id]}!")
    push_view()
    await ctx.wait(1.0)

    # ---------------------------------------------------------------- rounds
    round_records = []
    for _ in range(rounds):
        social_tools.expire_proposals(world)
        ui.set_header(banner=f"ROUND {world['round'] + 1}/{rounds}", sub="Everyone chooses 1-2 actions...")
        push_view()
        choices = await ctx.ask_many(players, lambda a: personality.choose_actions(world, a.id))
        rec_lines.clear()
        ui.set_header(sub="Actions play out")
        await turn_log.execute_round(world, {a.id: acts for a, acts in choices.items()}, tool_registry=registry,
                                     on_event=on_event)
        round_records.append((world["round"], list(rec_lines)))
        await ctx.wait(0.8)
    social_tools.expire_proposals(world)

    ### # ---------------------------------------------------------------- carry memory forward
    # for a in players:
    #     r = world["agents"][a.id]
    #     a.marks = json.loads(json.dumps(r.get("marks", {}), default=str))
    #     a.mingle_log = json.loads(json.dumps(r.get("mingle_log", []), default=str))
    # ctx.groups = json.loads(json.dumps(world.get("groups", {}), default=str))
    
    # ---------------------------------------------------------------- unbiased self-reflection (agent decides own slider shifts)
    reflect_schema = {
        "type": "object",
        "properties": {
            "shifts": {
                "type": "object",
                "description": "Optional dict of 0-2 trait names mapped to -1 or +1 based on your experience. Leave {} to stay true to yourself.",
                "additionalProperties": {"type": "integer", "enum": [-1, 1]},
            },
            "reason": {"type": "string", "description": "Why your outlook shifted or stayed unchanged"},
        },
        "required": ["shifts", "reason"],
    }
    for a in players:
        r = world["agents"][a.id]
        a.marks = json.loads(json.dumps(r.get("marks", {}), default=str))
        a.mingle_log = json.loads(json.dumps(r.get("mingle_log", []), default=str))

        my_events = "\n".join(private_by_agent.get(a.id, [])[-12:]) or "  (quiet homeroom)"
        refl = await ctx.ask(
            a, "",
            f"{label} just ended. Your current 0-10 sliders: {a.traits}.\n"
            f"What you personally experienced:\n{my_events}\n\n"
            "Did your experiences shift how you act or communicate, or did you stay true to yourself? "
            "You may return {} for no change, or adjust at most 2 traits by -1 or +1.",
            "reflect_traits", reflect_schema, {"shifts": {}, "reason": "Stayed true to myself."},
            mock={"shifts": {}, "reason": "No change."}, kind="homeroom reflect", system=HOMEROOM_SUFFIX,
        )
        applied = []
        for t, delta in list((refl.get("shifts") or {}).items())[:2]:
            if t in a.traits and delta in (-1, 1):
                old_v = a.traits[t]
                new_v = max(0, min(10, old_v + delta))
                if new_v != old_v:
                    a.traits[t] = new_v
                    applied.append(f"{t}: {old_v}->{new_v}")
        if applied:
            shift_txt = f"Trait shift ({', '.join(applied)}): {clip(refl.get('reason', ''), 90)}"
            private_by_agent[a.id].append(f"  [Self-Reflection] {shift_txt}")
            ui.event("system", f"{a.short} {shift_txt}", color="#38bdf8")

        if private_by_agent.get(a.id):
            ctx.records.log_private_note(a.id, f"--- {label} ---")
            for ln in private_by_agent[a.id]:
                ctx.records.log_private_note(a.id, ln)

    ctx.groups = json.loads(json.dumps(world.get("groups", {}), default=str))
    ctx.alliances.update_groups(ctx.groups, rnd=world.get("round"))
    ctx.alliances.update_marks({a.id: a.marks for a in players})
    problems = world.get("llm_problems", [])
    final_groups = list(world.get("groups", {}).values())
    ui.event("system", f"{label} over. Groups: " + ("; ".join(f"{g['id']}: {', '.join(ids[m].short for m in g['members'] if m in ids)}"
                                                                  for g in final_groups) or "none formed"))
    ui.set_header(banner=f"{label} OVER", sub=f"{len(final_groups)} group(s) formed")
    push_view()

    # ---------------------------------------------------------------- record
    out = [f"{len(players)} players, {rounds} rounds. Map: Lounge (open, crowded) and Kitchen (small, quiet).",
           "SPAWN (declared publicly vs where they really went):"] + spawn_lines
    out.append("ROUND BY ROUND:")
    for r, lines in round_records:
        out.append(f"Round {r}:")
        out += lines or ["  (nobody did anything)"]
    out.append("GROUPS AT THE END (they carry over and decide Tug of War teams):")
    out += [f"  {g['id']}: {', '.join(ids[m].label for m in g['members'] if m in ids)}" for g in final_groups] or ["  none formed"]
    if ctx.reveal:
        revealed = [f"  [{a.short}] {ln.strip()}" for a in players for ln in private_by_agent.get(a.id, [])]
        if revealed:
            out.append("PRIVATE INTERACTIONS REVEALED AFTER HOMEROOM:")
            out += revealed
    if problems:
        out.append(f"({len(problems)} unusable agent replies were ignored.)")
    return out