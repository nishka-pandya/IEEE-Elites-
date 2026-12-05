"""main.py - showcase runner (Person B's glue file).

Runs the Homeroom end to end:
  1. build the world and register 4 agents
  2. spawn phase: each agent declares a spot publicly and commits a spot privately
  3. rounds: every agent chooses 1-2 actions, then all are executed one after another
  4. save the log (and a separate file with the LLM calls, for debugging)

Before running, an LLM must be set (see run_showcase's `llm` argument).

Who does what:
  - Person A's files (map_grid, movement, turn_log) are only CALLED from here.
  - turn_log.execute_round runs `move` itself; every other tool is looked up in the
    TOOL_REGISTRY below, which is how Person A's code reaches Person B's social tools.
"""
import inspect
import json
import random

from map_grid import init_world, render_ascii, resolve_spawns          # Person A
from personality import choose_actions, choose_spawn, get_llm, make_agent, set_llm
from social_tools import (expire_proposals, invite_to_group, leave_group, mark_agent,
                          mingle, propose_alliance, respond_to_alliance)
from turn_log import execute_round, save_session                        # Person A

# The four showcase agents. Sliders and communication traits are 0.0 - 1.0.
# Anything not listed stays at 0.5 (neutral, adds nothing to the prompt).
# NOTE: map_grid.render_ascii draws each agent as the first letter of their name,
# so give agents names that start with different letters.
ROSTER = [
    # (id,   name,  personality sliders,                                          communication traits)
    ("ann", "Ann", {"kindness": 0.9, "trust": 0.8, "foresight": 0.3},             {"friendly": 0.9, "openness": 0.8}),
    ("bob", "Bob", {"trust": 0.1, "confidence": 0.7, "kindness": 0.2},            {"sarcasm": 0.9, "openness": 0.2}),
    ("cy",  "Cy",  {"leadership": 0.9, "confidence": 0.9, "foresight": 0.7},      {"pedantic": 0.9, "friendly": 0.3}),
    ("dee", "Dee", {"foresight": 0.9, "trust": 0.3, "leadership": 0.2},           {"openness": 0.1, "sarcasm": 0.3}),
]


# ---------------------------------------------------------------------------
# Tool registry: how execute_round reaches the social tools
# ---------------------------------------------------------------------------
def _safe_tool(name, fn):
    """Wrap a social tool so a bad LLM reply can never crash a round.

    execute_round calls tools as fn(world, agent_id, **args) with whatever args
    the model produced and has no error handling of its own. This wrapper:
      1. drops arguments the tool does not accept (including `llm`, so the model
         cannot override the LLM function),
      2. catches any error and returns a failure result instead of raising, and
         records it in world["llm_problems"],
      3. adds "success" next to "ok", so social-tool results look like move_agent's.
    """
    allowed = set(inspect.signature(fn).parameters) - {"world", "caller_id", "llm"}

    def run(world, agent_id, **args):
        clean = {k: v for k, v in args.items() if k in allowed}
        try:
            result = fn(world, agent_id, **clean)
        except Exception as exc:
            world.setdefault("llm_problems", []).append({
                "round": world.get("round", 0), "agent": agent_id, "kind": "tool",
                "problems": [f"{name} failed: {exc!r}"]})
            return {"ok": False, "success": False, "error": f"{name} failed: {exc}"}
        if isinstance(result, dict):
            result.setdefault("success", result.get("ok", False))
        return result

    return run


# `move` is not listed: execute_round handles it itself through movement.move_agent.
TOOL_REGISTRY = {name: _safe_tool(name, fn) for name, fn in {
    "mingle": mingle,
    "propose_alliance": propose_alliance,
    "respond_to_alliance": respond_to_alliance,
    "invite_to_group": invite_to_group,
    "leave_group": leave_group,
    "mark_agent": mark_agent,
}.items()}


# ---------------------------------------------------------------------------
# Printing helpers
# ---------------------------------------------------------------------------
def _describe_event(event):
    """One readable line for an executed action (plus the chat for mingle)."""
    args, result = event["args"], event["result"]
    ok = result.get("ok", result.get("success", False)) if isinstance(result, dict) else False
    detail = args.get("target_id") or args.get("direction") or args.get("proposal_id") \
        or args.get("group_id") or ""
    line = f"{event['actor']}: {event['tool']} {detail}".rstrip()
    line += "  (ok)" if ok else f"  (failed: {result.get('error') or result.get('reason')})"
    if event["tool"] == "mingle" and ok:
        for turn in result.get("transcript", []):
            line += f"\n      {turn['speaker']}: {turn['text']}"
    return line


def save_debug_log(world, path):
    """Write every LLM call and every logged problem to a separate JSON file.

    Person A's save_session does not save these, so without this they are lost
    when the run ends. Open the file to see exactly what each agent was asked
    and what it answered.
    """
    payload = {"llm_problems": world.get("llm_problems", []),
               "llm_trace": world.get("llm_trace", [])}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)


# ---------------------------------------------------------------------------
# The showcase run
# ---------------------------------------------------------------------------
def run_showcase(rounds=5, seed=42, llm=None,
                 log_path="homeroom_log.json", debug_path="homeroom_llm_debug.json"):
    """Run one Homeroom session.

    rounds:     how many action rounds to run after spawning.
    seed:       passed to init_world, and used to shuffle the order agents choose spawns in.
                (It does not make the LLM's replies repeatable.)
    llm:        your model function fn(system_prompt, user_message) -> reply text.
                Optional if you already called personality.set_llm(...) yourself.
    log_path:   where Person A's save_session writes the game log.
    debug_path: where the LLM calls and problems are written.
    """
    if llm is not None:
        set_llm(llm)
    if get_llm() is None:
        raise RuntimeError("No LLM set. Pass llm=... to run_showcase or call set_llm(...) first.")

    # --- 1. World and agents ---------------------------------------------------
    world = init_world(seed=seed)
    world["max_rounds"] = rounds          # lets prompts say "round 2 of 5"
    # Agents are added in ROSTER order. Person A's code acts on agents in this
    # order (spawn collisions, who moves first), so Ann always goes first.
    for agent_id, name, sliders, comm_traits in ROSTER:
        world["agents"][agent_id] = make_agent(agent_id, name, sliders, comm_traits)
    agent_ids = [row[0] for row in ROSTER]

    # --- 2. Spawn phase --------------------------------------------------------
    # Agents choose one at a time, in a shuffled order. Each declaration is public
    # straight away (world["declarations"]), so later agents can see earlier ones.
    order = agent_ids[:]
    random.Random(seed).shuffle(order)
    declarations, commits = {}, {}
    world["declarations"] = declarations
    for agent_id in order:
        declared, actual = choose_spawn(world, agent_id)    # (public spot #, private spot #)
        declarations[agent_id] = declared
        commits[agent_id] = actual

    # resolve_spawns returns one event per agent. NOTE: it marks `betrayed` whenever the
    # declared spot differs from the FINAL spot, so an honest agent who was bumped off a
    # contested spot is also counted. (To be discussed with Person A.)
    events = resolve_spawns(world, declarations, commits)
    print("=== SPAWN PHASE ===")
    for e in events:
        print(f"{e['actor']}: declared #{e['declared_spot']}, actual #{e['actual_spot']} "
              f"({e['room']})" + ("  <- said one thing, ended up elsewhere" if e["betrayed"] else ""))
    print(f"Spawn mismatches: {sum(e['betrayed'] for e in events)}")
    print(render_ascii(world))

    # --- 3. Rounds -------------------------------------------------------------
    for _ in range(rounds):
        expire_proposals(world)           # unanswered proposals past their last round lapse

        # Everyone chooses BEFORE anything is executed, so the choices are simultaneous.
        agent_actions = {agent_id: choose_actions(world, agent_id) for agent_id in agent_ids}

        # execute_round adds 1 to world["round"], then runs each agent's actions in order.
        round_events = execute_round(world, agent_actions, tool_registry=TOOL_REGISTRY)
        print(f"\n--- Round {world['round']} actions ---")
        for event in round_events:
            print(_describe_event(event))
        print(render_ascii(world))        # prints its own "ROUND n" header

    # --- 4. Save and summarize ---------------------------------------------------
    save_session(world, log_path)
    save_debug_log(world, debug_path)
    print("\n=== DONE ===")
    print("Groups:", {gid: g["members"] for gid, g in world.get("groups", {}).items()} or "none formed")
    print("LLM problems logged:", len(world.get("llm_problems", [])))
    return world


if __name__ == "__main__":
    # Connect your model here, for example:
    #   from my_llm import my_model
    #   run_showcase(llm=my_model)
    run_showcase()