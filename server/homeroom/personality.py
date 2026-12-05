"""personality.py (Person B) - sliders, prompts and the LLM decision brain.

Order of this file:
  1. Data (trait text, tool list, limits)
  2. set_llm / get_llm, extract_json, ask_llm   (LLM plumbing, errors, logging)
  3. make_agent, build_prompt                   (who the agent is)
  4. choose_actions                             (what to do each round)
  5. choose_spawn                               (where to spawn)

ROUND NUMBERS (important, because Person A's execute_round adds 1 to
world["round"] BEFORE it runs the actions):
  - While agents are CHOOSING, world["round"] is the last round that finished,
    so the round being decided is world["round"] + 1.
  - While actions are EXECUTING (for example inside mingle), world["round"] is
    the round being played.
"""
import inspect
import json
import movement   # Person A's file: get_valid_moves, get_visible_agents, in_interaction_range

try:  # Tournament server: one shared trait text for every phase (low / MEDIUM / high lines)
    from server.traits import describe_unit as _shared_trait_lines
except ImportError:  # running the homeroom on its own
    _shared_trait_lines = None

# ===========================================================================
# 1. Data used by the functions below (not functions themselves)
# ===========================================================================
SLIDER_TRAITS = ["kindness", "foresight", "confidence", "leadership", "trust"]
COMM_TRAITS = ["friendly", "sarcasm", "openness", "pedantic"]

# A slider at or below LOW_CUTOFF uses the "low" line, at or above HIGH_CUTOFF
# the "high" line. Values in between add nothing, so the prompt stays short and
# only the distinctive traits show up.
LOW_CUTOFF, HIGH_CUTOFF = 0.30, 0.70

TRAIT_LINES = {
    "kindness": {
        "low": "You look out for yourself first; other people's problems are not your concern unless they help you.",
        "high": "You genuinely care about other people's wellbeing and help them even when it costs you. You forgive mistakes easily.",
    },
    "foresight": {
        "low": "You react to what is in front of you and rarely plan ahead.",
        "high": "You think several steps ahead, weigh long-term consequences, and check people's past behavior before committing.",
    },
    "confidence": {
        "low": "You doubt your own judgment, ask for reassurance, and hesitate before committing.",
        "high": "You trust your own judgment, decide quickly, and do not change your plan just because someone doubts you.",
    },
    "leadership": {
        "low": "You prefer to follow other people's plans rather than lead.",
        "high": "You take charge, propose plans, and expect others to follow your direction.",
    },
    "trust": {
        "low": "You are suspicious and want proof before you believe anyone.",
        "high": "You take people at their word and give them the benefit of the doubt.",
    },
    "friendly": {
        "low": "Your tone is cold and businesslike; you skip small talk.",
        "high": "Your tone is warm and friendly; you use people's names and show interest in them.",
    },
    "sarcasm": {
        "low": "You are sincere and say exactly what you mean. You do not use sarcasm.",
        "high": "You often use dry, sarcastic humor, especially when you disagree. Never use sarcasm when making a promise or stating the terms of a proposal.",
    },
    "openness": {
        "low": "You are guarded and reveal little about your plans or goals; you often answer questions with questions.",
        "high": "You share your plans, goals and reasoning freely.",
    },
    "pedantic": {
        "low": "You speak casually, with slang and contractions.",
        "high": "You speak in precise, formal language and like to correct imprecision.",
    },
}

# tool name -> (required argument names, one-line description shown to the LLM).
# The argument names must match the parameter names of the functions in
# social_tools.py (and "direction" for move), because main.py calls them as fn(**args).
TOOLS = {
    "move": (["direction"], 'move(direction): walk one tile: "up", "down", "left", "right" or "stay". Walls and other agents block you.'),
    "mingle": (["target_id", "opening_message"], "mingle(target_id, opening_message, max_exchanges=2): short private chat with a nearby agent. Uses one slot."),
    "propose_alliance": (["target_id", "terms"], 'propose_alliance(target_id, terms, visibility="private"): offer an alliance to a nearby agent.'),
    "respond_to_alliance": (["proposal_id", "response"], 'respond_to_alliance(proposal_id, response, counter_terms=""): response is "accept", "reject" or "counter".'),
    "invite_to_group": (["group_id", "target_id"], "invite_to_group(group_id, target_id): invite someone into a group you belong to."),
    "leave_group": (["group_id"], "leave_group(group_id, announce=false): leave a group."),
    "mark_agent": (["target_id", "stance", "confidence", "reason"], 'mark_agent(target_id, stance, confidence, reason): privately record "ally", "neutral" or "enemy" with a 0-1 confidence.'),
}

MAX_TEXT = 240   # longest free-text field we accept; matches Person A's validate_actions limit


# ===========================================================================
# 2. LLM plumbing: the default model, JSON reading, safe calls with logging
# ===========================================================================
_DEFAULT_LLM = None   # set once with set_llm(); kept out of `world` so world stays JSON-safe


def set_llm(fn):
    """Set the model function once: fn(system_prompt, user_message) -> reply text."""
    global _DEFAULT_LLM
    _DEFAULT_LLM = fn


def get_llm():
    """Return the model function set with set_llm (or None if none was set)."""
    return _DEFAULT_LLM


def _resolve_llm(llm):
    """Use the llm passed in, else the default. Raise a clear error if there is neither."""
    llm = llm or _DEFAULT_LLM
    if llm is None:
        raise ValueError("No LLM set. Call set_llm(...) first, or pass llm=...")
    return llm


def extract_json(text):
    """Pull JSON out of an LLM reply. Returns the parsed value, or None.

    Models sometimes wrap JSON in chatter or code fences, so if a straight
    parse fails we look for the outermost [...] and then {...}.
    """
    text = str(text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for open_char, close_char in (("[", "]"), ("{", "}")):
        start, end = text.find(open_char), text.rfind(close_char)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                continue
    return None


async def ask_llm(world, agent_id, kind, system, user, llm, retries=0):  # ASYNC
    """Call the LLM without ever crashing the game, and keep a record of the call.

    - If the call raises an error, or the reply is empty, it tries again
      `retries` more times. Retries are OFF by default (retries=0), so a failed
      call is simply logged and "" is returned.
    - Every call is added to world["llm_trace"] with the round, agent, kind
      ("actions", "spawn", "mingle"), the user message, the reply, how many
      attempts it took, and any error. The system prompt is long, so it is
      only stored if you set world["trace_system"] = True.
      (The round is world["round"] at the time of the call; see the note at the
      top of this file.)
    - If the call failed, a note is added to world["llm_problems"].
    - Returns the reply text, or "" if every attempt failed.
    """
    reply, error, attempts = "", None, 0
    for attempts in range(1, retries + 2):
        try:
            # ASYNC: the model function may be async, and is told who is asking and what for
            result = llm(system, user, kind=kind, agent_id=agent_id) if _takes_routing(llm) else llm(system, user)
            if inspect.isawaitable(result):
                result = await result
            reply = str(result or "")
            error = None if reply.strip() else "empty reply"
        except Exception as exc:             # network errors, rate limits, etc.
            reply, error = "", repr(exc)
        if error is None:
            break

    world.setdefault("llm_trace", []).append({
        "round": world.get("round", 0),
        "agent": agent_id,
        "kind": kind,
        "attempts": attempts,
        "system": system if world.get("trace_system") else None,
        "user": user,
        "reply": reply,
        "error": error,
    })
    if error is not None:
        world.setdefault("llm_problems", []).append({
            "round": world.get("round", 0), "agent": agent_id,
            "kind": kind, "problems": [f"LLM call failed after {attempts} attempt(s): {error}"],
        })
    return reply


def _takes_routing(llm):
    """True if the model function accepts kind= and agent_id= (the tournament server's does)."""
    try:
        params = inspect.signature(llm).parameters
    except (TypeError, ValueError):
        return False
    return "kind" in params or any(p.kind == p.VAR_KEYWORD for p in params.values())


# ===========================================================================
# 3. make_agent and build_prompt
# ===========================================================================
def make_agent(agent_id, name, sliders=None, comm_traits=None, mingle_slots=3):
    """Build one agent record. Sliders and communication traits are 0.0-1.0.

    Anything you leave out defaults to 0.5 (neutral, so it adds nothing to the
    prompt). Values outside 0-1 are clamped. A misspelled trait name raises an
    error immediately, so typos don't silently do nothing.
    """
    sliders = sliders or {}
    comm_traits = comm_traits or {}

    unknown = [k for k in sliders if k not in SLIDER_TRAITS]
    unknown += [k for k in comm_traits if k not in COMM_TRAITS]
    if unknown:
        raise ValueError(f"Unknown trait name(s): {unknown}")

    return {
        "id": agent_id,
        "name": name,
        "sliders": {t: max(0.0, min(1.0, float(sliders.get(t, 0.5)))) for t in SLIDER_TRAITS},
        "comm_traits": {t: max(0.0, min(1.0, float(comm_traits.get(t, 0.5)))) for t in COMM_TRAITS},
        "mingle_slots": mingle_slots,
        "marks": {},          # target_id -> {"stance", "confidence", "reason", "history"}
        "pos": None,          # Person A's resolve_spawns sets this when the agent spawns
    }


def build_prompt(agent, past_session_summary=""):
    """Turn the agent's sliders into its system prompt (who it is, how it talks)."""

    def lines_for(values):
        if _shared_trait_lines is not None:  # tournament: same text as the games, incl. medium values
            return _shared_trait_lines(values, list(values))
        out = []
        for trait, value in values.items():
            if value <= LOW_CUTOFF:
                out.append(TRAIT_LINES[trait]["low"])
            elif value >= HIGH_CUTOFF:
                out.append(TRAIT_LINES[trait]["high"])
            # middle values: no line on purpose
        return out

    who = lines_for(agent["sliders"]) or ["You have no strong personality traits; act naturally."]
    how = lines_for(agent["comm_traits"]) or ["You speak in an ordinary, neutral way."]

    return "\n".join([
        f"You are {agent['name']} (id: {agent['id']}), an agent in the Homeroom: a shared space "
        "with two rooms, the Lounge (open and crowded) and the Kitchen (small and quiet).",
        "Nobody is in charge; everyone has equal authority. You meet other agents here between "
        "challenges. Get to know them, decide who you trust, and form alliances (groups) you believe in.",
        "",
        "WHO YOU ARE:",
        *[f"- {line}" for line in who],
        "",
        "HOW YOU TALK:",
        *[f"- {line}" for line in how],
        "",
        "WHAT YOU REMEMBER FROM BEFORE:",
        past_session_summary.strip() or "Nothing yet; this is your first session.",
        "",
        "RULES:",
        "- Act and speak in character, consistently.",
        "- Only rely on what is in your memory or what you can see now. Never invent past events.",
        "- Keep any message short (a sentence or two).",
    ])


# ===========================================================================
# 4. choose_actions
# ===========================================================================
async def choose_actions(world, agent_id, llm=None, max_actions=2):  # ASYNC
    """Ask the agent's LLM what to do this round and return 1-2 valid actions.

    Normally you call choose_actions(world, agent_id) after set_llm(...).
    `llm` is optional and only overrides the default (handy in tests):
    llm(system_prompt, user_message) -> reply text.

    Returns a list like:
        [{"tool": "mingle", "args": {"target_id": "a2", "opening_message": "Hi!"}}]
    An empty list means "do nothing" (also returned if the reply is unusable).
    Dropped actions and bad replies are recorded in world["llm_problems"].
    """
    llm = _resolve_llm(llm)

    # Marks are read through social_tools.get_marks. The import is inside the
    # function because social_tools itself imports this file (avoids a circular import).
    from social_tools import get_marks

    agent = world["agents"][agent_id]
    if agent.get("pos") is None:
        raise ValueError(f"Agent '{agent_id}' has no position yet. "
                         "Run the spawn phase before choose_actions.")

    played = world.get("round", 0)    # last finished round (see note at top of file)
    upcoming = played + 1             # the round the agent is deciding for

    # --- system prompt: personality + the tools the agent may use ---
    system = build_prompt(agent, world.get("past_summaries", {}).get(agent_id, ""))
    system += "\n\nTOOLS YOU CAN USE (max %d actions per round):\n" % max_actions
    system += "\n".join(f"- {desc}" for _, desc in TOOLS.values())

    # --- user message: what the agent can see right now ---
    total = world.get("max_rounds")
    round_label = f"ROUND {upcoming} of {total}" if total else f"ROUND {upcoming}"
    lines = [f"{round_label}. You are at {agent['pos']} in the {agent.get('room', 'homeroom')}. "
             f"Mingle slots left: {agent['mingle_slots']}.",
             "Distances count steps up, down, left or right (no diagonals). You can see agents up to "
             "4 steps away if no wall is between you, but you can only talk to them (mingle, propose, "
             "invite) within 3 steps. Agents act one after another within a round, so positions can "
             "change before your action runs."]

    lines.append("Directions you can move right now: "
                 + ", ".join(movement.get_valid_moves(world, agent_id)) + ".")

    visible = movement.get_visible_agents(world, agent_id)
    if visible:
        lines.append("Agents you can see:")
        for other in visible:
            near = movement.in_interaction_range(world, agent_id, other["id"])
            lines.append(f"- {other['name']} (id: {other['id']}) at {other['pos']}"
                         + (" [close enough to talk]" if near else " [too far to talk; move closer]"))
    else:
        lines.append("You cannot see anyone right now.")

    my_groups = [g for g in world.get("groups", {}).values() if agent_id in g["members"]]
    if my_groups:
        g = my_groups[0]
        lines.append(f"Your group: {g['id']}, members {g['members']}.")
    else:
        lines.append("You are not in a group.")

    # Requests addressed to this agent that it can still answer this coming round:
    # made in an earlier round, still pending, and not past their last answerable round.
    pending = [p for p in world.get("proposals", {}).values()
               if p.get("to") == agent_id and p.get("status") == "pending"
               and p.get("round", 0) <= played
               and upcoming <= p.get("expires_round", upcoming)]
    if pending:
        lines.append("Requests waiting for your answer:")
        for p in pending:
            lines.append(f"- {p['id']} from {p['from']} (answer by round {p['expires_round']}): "
                         f"{p.get('terms') or p['kind']}")

    # What happened to this agent's offers in the round that just finished.
    news = [n["text"] for n in world.get("notices", [])
            if agent_id in n["to"] and n["round"] == played]
    if news:
        lines.append("News from last round:")
        lines.extend(f"- {text}" for text in news)

    marks = get_marks(world, agent_id).get("marks", {})
    if marks:
        lines.append("Your private marks:")
        for target, m in marks.items():
            lines.append(f"- {target}: {m['stance']} ({m['confidence']:.1f}) - {m['reason']}")

    lines.append(
        f"\nChoose up to {max_actions} actions. Reply with JSON only, a list such as "
        '[{"tool": "mingle", "args": {"target_id": "a2", "opening_message": "Hi, who are you?"}}]. '
        "Reply [] to do nothing."
    )

    # --- ask the model (no retry: a bad reply is logged and the agent does nothing) ---
    reply = await ask_llm(world, agent_id, "actions", system, "\n".join(lines), llm)  # ASYNC
    data = extract_json(reply)

    problems = []
    if data is None:
        problems.append("reply was not valid JSON")
        data = []
    if isinstance(data, dict):               # tolerate one action sent without a list
        data = [data]
    if not isinstance(data, list):
        problems.append("reply was not a list of actions")
        data = []

    # --- keep only actions that are well-formed ---
    actions = []
    for item in data:
        if not isinstance(item, dict) or item.get("tool") not in TOOLS:
            problems.append(f"dropped unknown action: {str(item)[:80]}")
            continue
        required, _ = TOOLS[item["tool"]]
        # accept {"tool": ..., "args": {...}} or arguments placed next to "tool"
        args = item["args"] if isinstance(item.get("args"), dict) else \
            {k: v for k, v in item.items() if k != "tool"}
        missing = [r for r in required if r not in args]
        if missing:
            problems.append(f"{item['tool']}: missing {missing}")
            continue
        if len(actions) == max_actions:
            problems.append(f"dropped extra action: {item['tool']}")
            continue
        args = {k: (v[:MAX_TEXT] if isinstance(v, str) else v) for k, v in args.items()}
        actions.append({"tool": item["tool"], "args": args})

    if problems:
        world.setdefault("llm_problems", []).append({
            "round": played, "agent": agent_id, "kind": "actions", "problems": problems})
    return actions


# ===========================================================================
# 5. choose_spawn
# ===========================================================================
def _spot_room(world, spot_number):
    """'Kitchen' or 'Lounge' for a numbered spawn spot (read from the grid, no map_grid import)."""
    x, y = world["spawn_spots"][spot_number]
    return "Kitchen" if world["grid"][y][x] == "," else "Lounge"


def _as_spot_number(world, value):
    """Turn a reply value (2, 2.0 or "2") into a valid spawn spot number, or None."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number in world["spawn_spots"] else None


async def choose_spawn(world, agent_id, llm=None):  # ASYNC
    """Ask the agent where to spawn. Returns (declared_spot, actual_spot) as spot numbers.

    declared_spot is what the agent tells everyone publicly. actual_spot is
    where it really goes. They can differ, which is the betrayal case: Person
    A's resolve_spawns compares them. Spots are the numbers in
    world["spawn_spots"] (1-8: 1-4 Lounge, 5-8 Kitchen).

    If the reply is unusable or a spot is invalid, we fall back safely:
      - declared invalid, actual valid  -> declared = actual (as if honest)
      - actual invalid, declared valid  -> actual = declared
      - both invalid                    -> the first spot nobody has declared yet
    Every fallback is written to world["llm_problems"].
    """
    llm = _resolve_llm(llm)

    agent = world["agents"][agent_id]
    spots = world["spawn_spots"]
    seen = {k: v for k, v in world.get("declarations", {}).items() if k != agent_id}

    system = build_prompt(agent, world.get("past_summaries", {}).get(agent_id, ""))
    others = [a["name"] for i, a in world["agents"].items() if i != agent_id]

    lines = ["SPAWN CHOICE. These are the numbered spawn spots:"]
    for number, pos in spots.items():
        lines.append(f"- Spot {number}: {_spot_room(world, number)}, at {pos}")
    lines += [
        "The Lounge is open and crowded, with many agents. The Kitchen is small and quiet, "
        "with few agents. Pick the room that suits your personality.",
        f"Other agents: {', '.join(others) if others else 'none'}.",
    ]
    if seen:
        lines.append("Spots other agents have declared publicly: " +
                     ", ".join(f"{k}: spot {v}" for k, v in seen.items()))
    lines.append(
        "Choose two spots. \"declared\" is what you tell everyone publicly. \"actual\" is "
        "where you really spawn. They may be the same or different; decide in character. "
        "If two agents end up on the same spot, one of them is moved to a free spot. "
        'Reply with JSON only: {"declared": <spot number>, "actual": <spot number>, "reason": "one sentence"}'
    )
    reply = await ask_llm(world, agent_id, "spawn", system, "\n".join(lines), llm)  # ASYNC
    data = extract_json(reply)
    if not isinstance(data, dict):
        data = {}

    declared = _as_spot_number(world, data.get("declared"))
    actual = _as_spot_number(world, data.get("actual"))

    problems = []
    if declared is None and actual is None:
        taken = set(seen.values())
        fallback = next((n for n in spots if n not in taken), next(iter(spots)))
        declared = actual = fallback
        problems.append(f"no valid spawn spots in reply; used fallback spot {fallback}")
    elif declared is None:
        declared = actual
        problems.append("declared spot invalid; used actual spot")
    elif actual is None:
        actual = declared
        problems.append("actual spot invalid; used declared spot")

    if problems:
        world.setdefault("llm_problems", []).append({
            "round": world.get("round", 0), "agent": agent_id, "kind": "spawn", "problems": problems})

    # Keep the agent's reason for later (useful when you analyse declared vs. actual)
    world.setdefault("spawn_reasons", {})[agent_id] = str(data.get("reason", ""))[:MAX_TEXT]
    return declared, actual