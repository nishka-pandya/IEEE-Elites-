"""Roster: the tournament's agents and their personalities, frozen once.

The first time a tournament starts, the agents file (e.g. agents.json) is read,
turned into profiles and written to tournaments/<name>/roster.json together with
a SHA-256 hash. From then on the tournament ONLY reads roster.json, and checks
the hash every time, so personalities cannot change mid-tournament and agents
are never regenerated.
"""
from __future__ import annotations

import hashlib
import json
import os

from .traits import TRAIT_NAMES

COLORS = [
    "#249f9c", "#ed1b76", "#f5c846", "#78aaff", "#b478ff", "#ff8c46",
    "#5adc78", "#f0f0f0", "#ff6496", "#64dcdc", "#c8c85a", "#a06e50",
]
DEFAULT_NUMBERS = [1, 67, 101, 199, 218, 240, 456, 212, 69, 120, 333, 388]
# cartoon face icons (drawn by web/faces.js); kept in sync with FACES there
ICONS = ["smiley", "grin", "shades", "sleepy", "grumpy", "wink", "starry", "lovestruck", "shocked", "silly",
         "mustache", "pirate", "nerd", "robot", "cat", "alien", "cyclops", "masked"]
MAX_AGENTS = 12


class RosterError(SystemExit):
    pass


def _canonical(profiles: list[dict]) -> str:
    return json.dumps(profiles, sort_keys=True, separators=(",", ":"))


def digest(profiles: list[dict]) -> str:
    return hashlib.sha256(_canonical(profiles).encode()).hexdigest()


def parse_agents_file(path: str, limit: int | None = None) -> list[dict]:
    """Read an agents file (list, or {"agents": [...]}) into profiles. Traits 0-10, missing = 5."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("agents", data) if isinstance(data, dict) else data
    if limit:
        entries = entries[:limit]
    profiles, used = [], set()
    for i, e in enumerate(entries):
        raw = {k.lower(): v for k, v in {**e, **e.get("traits", {})}.items()}
        unknown = [k for k in raw if k not in TRAIT_NAMES and k not in ("name", "number", "traits", "color", "team", "icon")]
        if unknown:
            raise RosterError(f"{path}: agent #{i + 1} has unknown field(s) {unknown}. Traits: {', '.join(TRAIT_NAMES)}")
        traits = {}
        for t in TRAIT_NAMES:
            try:
                v = int(raw.get(t, 5))
            except (TypeError, ValueError):
                raise RosterError(f"{path}: agent #{i + 1} trait '{t}' must be a number 0-10")
            if not 0 <= v <= 10:
                raise RosterError(f"{path}: agent #{i + 1} trait '{t}' = {v}; must be 0-10")
            traits[t] = v
        number = raw.get("number")
        if number is None:
            number = next(n for n in DEFAULT_NUMBERS + list(range(500, 999)) if n not in used)
        number = int(number)
        if number in used:
            raise RosterError(f"{path}: player number {number} is used twice")
        used.add(number)
        profiles.append({
            "id": f"p{number:03d}",
            "number": number,
            "short": f"{number:03d}",
            "name": raw.get("name") or f"Player {number:03d}",
            "color": raw.get("color") or COLORS[i % len(COLORS)],
            "icon": str(raw.get("icon") or ICONS[i % len(ICONS)]),
            "traits": traits,
        })
    if len(profiles) < 2:
        raise RosterError(f"{path}: need at least 2 agents")
    return profiles


def freeze_or_load(tournament_dir: str, agents_file: str | None, limit: int | None = None) -> list[dict]:
    """Create roster.json the first time; afterwards load it and verify its hash."""
    os.makedirs(tournament_dir, exist_ok=True)
    path = os.path.join(tournament_dir, "roster.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        profiles = saved["agents"]
        if digest(profiles) != saved["sha256"]:
            raise RosterError(f"{path} was modified after the tournament started (hash mismatch). "
                              "Personalities must not change mid-tournament. Restore it or start a new tournament.")
        if agents_file:
            print(f"[roster] Tournament already has a frozen roster; ignoring {agents_file}.")
        return profiles
    if not agents_file:
        raise RosterError("New tournament: pass --roster agents.json")
    profiles = parse_agents_file(agents_file, limit)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"source": os.path.abspath(agents_file), "sha256": digest(profiles), "agents": profiles}, f, indent=2)
    print(f"[roster] Froze {len(profiles)} agents into {path}")
    return profiles


def profiles_from_setup(agents: list) -> list[dict]:
    """Players built in the browser's character creator -> roster profiles. Raises ValueError with a
    message the UI can show if something is wrong."""
    import re
    if not isinstance(agents, list) or not 2 <= len(agents) <= MAX_AGENTS:
        raise ValueError(f"A tournament needs 2 to {MAX_AGENTS} players.")
    profiles, used = [], set()
    for i, e in enumerate(agents):
        if not isinstance(e, dict):
            raise ValueError(f"Player #{i + 1} is not valid.")
        name = " ".join(str(e.get("name") or "").split())[:24] or f"Player {i + 1}"
        try:
            number = int(e.get("number"))
        except (TypeError, ValueError):
            raise ValueError(f"{name}: player number must be a whole number.")
        if not 1 <= number <= 999:
            raise ValueError(f"{name}: player number must be 1-999.")
        if number in used:
            raise ValueError(f"Player number {number:03d} is used twice.")
        used.add(number)
        color = str(e.get("color") or COLORS[i % len(COLORS)])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = COLORS[i % len(COLORS)]
        icon = str(e.get("icon") or "")
        if icon not in ICONS:
            icon = ICONS[i % len(ICONS)]
        traits_in = e.get("traits") or {}
        traits = {}
        for t in TRAIT_NAMES:
            try:
                v = int(traits_in.get(t, 5))
            except (TypeError, ValueError):
                raise ValueError(f"{name}: trait '{t}' must be a number 0-10.")
            traits[t] = max(0, min(10, v))
        profiles.append({"id": f"p{number:03d}", "number": number, "short": f"{number:03d}", "name": name,
                         "color": color, "icon": icon, "traits": traits})
    return profiles


def freeze_profiles(tournament_dir: str, profiles: list[dict], source: str) -> list[dict]:
    """New round with the SAME agents: write their starting profiles into a fresh tournament folder."""
    os.makedirs(tournament_dir, exist_ok=True)
    path = os.path.join(tournament_dir, "roster.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"source": source, "sha256": digest(profiles), "agents": profiles}, f, indent=2)
    print(f"[roster] New round: {len(profiles)} agents (starting personalities) -> {path}")
    return profiles


def verify(tournament_dir: str, profiles: list[dict]):
    """Called before every phase: the frozen roster on disk must still match what is running."""
    with open(os.path.join(tournament_dir, "roster.json"), encoding="utf-8") as f:
        saved = json.load(f)
    if digest(saved["agents"]) != saved["sha256"] or digest(profiles) != saved["sha256"]:
        raise RosterError("Roster changed during the tournament (hash mismatch). Stopping.")
