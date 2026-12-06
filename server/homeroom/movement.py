from map_grid import get_room

DIRECTIONS = {
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
    "stay": (0, 0),
}


def get_valid_moves(world: dict, agent_id: str) -> list[str]:
    """Returns unblocked directions ('up', 'down', 'left', 'right', 'stay'). Only walls block movement. """
    agent = world["agents"][agent_id]
    ax, ay = agent["pos"]
    # occupied = {
    #     other["pos"]
    #     for oid, other in world["agents"].items()
    #     if oid != agent_id and other.get("pos") is not None
    # }

    valid = ["stay"]
    for direction, (dx, dy) in DIRECTIONS.items():
        if direction == "stay":
            continue
        nx, ny = ax + dx, ay + dy
        if get_room(world, (nx, ny)) != "wall": # and (nx, ny) not in occupied
            valid.append(direction)
    return valid


def move_agent(world: dict, agent_id: str, direction: str) -> dict:
    """Moves an agent one tile if valid and updates their room tag."""
    direction = direction.lower().strip()
    valid = get_valid_moves(world, agent_id)
    agent = world["agents"][agent_id]

    if direction not in valid:
        return {
            "success": False,
            "reason": f"Blocked or invalid direction '{direction}'. Valid: {valid}",
            "pos": agent["pos"],
            "room": agent["room"],
        }

    dx, dy = DIRECTIONS[direction]
    nx, ny = agent["pos"][0] + dx, agent["pos"][1] + dy
    agent["pos"] = (nx, ny)
    agent["room"] = get_room(world, (nx, ny))

    return {
        "success": True,
        "direction": direction,
        "pos": agent["pos"],
        "room": agent["room"],
    }


def _has_line_of_sight(world: dict, p1: tuple[int, int], p2: tuple[int, int]) -> bool:
    """Bresenham grid line check so walls block vision between rooms."""
    x0, y0 = p1
    x1, y1 = p2
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy

    while (x0, y0) != (x1, y1):
        if (x0, y0) != p1 and get_room(world, (x0, y0)) == "wall":
            return False
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy
    return True


def get_visible_agents(world: dict, agent_id: str, radius: int = 4) -> list[dict]:
    """
    Returns ONLY id, name, and pos of agents within `radius` tiles
    and unobstructed by walls. Agents must use `mingle` to learn more.
    """
    me = world["agents"][agent_id]
    mx, my = me["pos"]
    visible = []

    for other_id, other in world["agents"].items():
        if other_id == agent_id or not other.get("pos"):
            continue
        ox, oy = other["pos"]
        dist = abs(mx - ox) + abs(my - oy)
        if dist <= radius and _has_line_of_sight(world, (mx, my), (ox, oy)):
            visible.append({
                "id": other_id,
                "name": other["name"],
                "pos": other["pos"],
            })
    return visible


def in_interaction_range(
    world: dict, agent_a: str, agent_b: str, max_dist: int = 3
) -> bool:
    """Checks if two agents are within `max_dist` tiles and have line of sight."""
    if agent_a not in world["agents"] or agent_b not in world["agents"]:
        return False
    p1 = world["agents"][agent_a]["pos"]
    p2 = world["agents"][agent_b]["pos"]
    dist = abs(p1[0] - p2[0]) + abs(p1[1] - p2[1])
    return dist <= max_dist and _has_line_of_sight(world, p1, p2)

