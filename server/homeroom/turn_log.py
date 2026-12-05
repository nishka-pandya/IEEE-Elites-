import inspect
import json
from typing import Callable
from movement import move_agent

MAX_TEXT_LEN = 240  # Caps free-text messages/terms/reasons per your spec


def validate_actions(actions: list[dict], max_actions: int = 2) -> list[dict]:
    """Enforces the 1–2 action cap per round and trims long text fields."""
    if not isinstance(actions, list):
        return []

    cleaned = []
    for act in actions[:max_actions]:
        if not isinstance(act, dict) or "tool" not in act:
            continue
        args = dict(act.get("args", {}))
        for k, v in args.items():
            if isinstance(v, str) and len(v) > MAX_TEXT_LEN:
                args[k] = v[:MAX_TEXT_LEN] + "..."
        cleaned.append({"tool": act["tool"], "args": args})
    return cleaned


async def execute_round(  # ASYNC: tools like mingle wait for other agents' replies over the network
    world: dict,
    agent_actions: dict[str, list[dict]],
    tool_registry: dict[str, Callable] | None = None,
    on_event: Callable | None = None,  # ASYNC: optional, called after every action (live UI updates)
) -> list[dict]:
    """
    Oversees one full round:
    1. Validates each agent's 1-2 chosen actions.
    2. Executes movement or social tools in turn order.
    3. Records every executed action and outcome into world['log'].
    """
    world["round"] += 1
    round_num = world["round"]
    tool_registry = tool_registry or {}
    round_events = []

    for agent_id in world["agents"]:
        raw_actions = agent_actions.get(agent_id, [])
        valid_actions = validate_actions(raw_actions, max_actions=2)

        for action in valid_actions:
            tool_name = action["tool"]
            args = action["args"]

            if tool_name == "move":
                result = move_agent(world, agent_id, args.get("direction", "stay"))
            elif tool_name in tool_registry:
                result = tool_registry[tool_name](world, agent_id, **args)
                if inspect.isawaitable(result):  # ASYNC
                    result = await result
            else:
                result = {"success": False, "error": f"Unknown tool '{tool_name}'"}

            event = {
                "round": round_num,
                "type": "action",
                "actor": agent_id,
                "tool": tool_name,
                "args": args,
                "result": result,
            }
            world["log"].append(event)
            round_events.append(event)
            if on_event is not None:  # ASYNC
                maybe = on_event(event)
                if inspect.isawaitable(maybe):
                    await maybe

    return round_events


def save_session(world: dict, filepath: str = "homeroom_log.json") -> None:
    """Exports full turn history, surviving groups, and agent states to JSON."""
    payload = {
        "seed": world["seed"],
        "rounds_played": world["round"],
        "groups": world["groups"],
        "agents": world["agents"],
        "log": world["log"],
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def load_session(filepath: str = "homeroom_log.json") -> dict:
    """Loads prior session logs and persistent alliances."""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

