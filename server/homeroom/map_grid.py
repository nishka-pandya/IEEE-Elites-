import random

DEFAULT_LAYOUT = [
    "############", # 12
    "#.......#,,#",
    "#.......#,,#",
    "#.......#,,#",
    "#..........#", #connect door
    "#..........#", #connect door
    "#.......#,,#",
    "#.......#,,#",
    "#.......#,,#",
    "############",
]

SPAWN_SPOTS = {
    1: (2, 2), # Lounge top left
    2: (5, 2), # Lounge top middle
    3: (2, 7), # Lounge bottom left
    4: (5, 7), # Lounge bottom middle
    5: (9, 2), # Kitchen top
    6: (10, 3), # Kitchen middle top
    7: (9, 7), # Kitchen bottom
    8: (10, 6), # Kitchen middle bottom
}

def init_world(seed: int = 42, previous_log: dict | None = None) -> dict:
    """Initializes the 2D grid and shared world state."""
    random.seed(seed)
    grid = [list(row) for row in DEFAULT_LAYOUT]

    persisted_groups = previous_log.get("groups", {}) if previous_log else {}

    return {
        "seed": seed,
        "round": 0,
        "grid": grid,
        "height": len(grid),
        "width": len(grid[0]),
        "spawn_spots": SPAWN_SPOTS,
        "agents": {}, 
        "proposals": {},
        "groups": persisted_groups,
        "log": [], #chronological record of all events, so everything info
    }

def get_room(world: dict, pos: tuple[int, int]) -> str:
    """Returns 'wall', 'lounge', or 'kitchen' for a given (x, y) position."""
    x, y = pos
    if not (0 <= y < world["height"] and 0 <= x < world["width"]):
        return "wall"
    tile = world["grid"][y][x]
    if tile == "#":
        return "wall"
    return "kitchen" if tile == "," else "lounge"

def resolve_spawns(
        world: dict,
        declarations: dict[str, int],
        commits: dict[str, int],
) -> list[dict]:
    """ Places agents at their committed spawn spots and logs any gap/betrayal between what an agent declared publicly vs where they actually spawned."""
    # occupied = set()
    spawn_events = []

    for agent_id, agent in world["agents"].items():
        declaredSpot = declarations.get(agent_id, 1)
        committedSpot = commits.get(agent_id, declaredSpot)

        pos = world["spawn_spots"].get(committedSpot, (2,2))

        # if pos in occupied:
        #     for altSpot, altPos in world["spawn_spots"].items():
        #         if altPos not in occupied:
        #             pos = altPos
        #             committedSpot = altSpot
        #             break

        # occupied.add(pos)
        agent["pos"] = pos
        agent["room"] = get_room(world, pos)
        agent["declared_spawn"] = declaredSpot
        agent["actual_spawn"] = committedSpot

        betrayed = declaredSpot != committedSpot
        event = {
            "round": 0,
            "type": "spawn",
            "actor": agent_id,
            "declared_spot": declaredSpot,
            "actual_spot": committedSpot,
            "pos": pos,
            "room": agent["room"],
            "betrayed": betrayed,
        }
        spawn_events.append(event)
        world["log"].append(event)
        
    return spawn_events

def render_ascii(world: dict) -> str:
    """Renders the 2D Lounge/Kitchen grid and recent events for the run/showing"""
    display = [row[:] for row in world["grid"]]

    for agent_id, agent in world["agents"].items():
        if agent.get("pos"):
            x, y = agent["pos"]
            display[y][x] = agent["name"][0].upper()

    lines = [f"\n=== HOMEROOM | ROUND {world['round']} ==="]
    lines.append("  [LOUNGE]       [KITCHEN]")
    for row in display:
        lines.append("   " + "".join(row))

    lines.append("\nAgents:")
    for aid, a in world["agents"].items():
        lines.append(
            f"  {a['name']} ({a['name'][0].upper()}): pos={a['pos']} room={a['room']} "
            f"(declared #{a.get('declared_spawn')} -> actual #{a.get('actual_spawn')})"
        )

    return "\n".join(lines)