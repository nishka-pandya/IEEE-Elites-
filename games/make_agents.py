"""Interactively create a personality file for the games.

    python make_agents.py                 # writes agents.json
    python make_agents.py my_team.json    # custom file name

Then run any game with:  python tug_of_war.py --agents my_team.json
"""
import json
import random
import sys

from common import TRAIT_NAMES, TRAITS

GROUPS = [("Personality traits", TRAIT_NAMES[:5]), ("Communication traits", TRAIT_NAMES[5:])]


def ask_int(prompt, lo, hi, default):
    while True:
        raw = input(f"{prompt} [{default}]: ").strip().lower()
        if raw == "":
            return default
        if raw in ("r", "random"):
            return random.randint(lo, hi)
        if raw.isdigit() and lo <= int(raw) <= hi:
            return int(raw)
        print(f"  enter a number {lo}-{hi}, 'r' for random, or press Enter for {default}")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "agents.json"
    print("Build agent personalities. Traits are 0-10 (0-3 low, 4-6 medium, 7-10 high).")
    print("Press Enter to keep the default, or type 'r' for a random value.\n")
    for t in TRAIT_NAMES:
        print(f"  {t:<11} low: {TRAITS[t][0]}\n  {'':<11} high: {TRAITS[t][2]}")
    print()
    n = ask_int("How many agents", 1, 12, 8)
    agents, used = [], set()
    for i in range(n):
        print(f"\n--- Agent {i + 1} of {n} ---")
        name = input("  Name (optional): ").strip() or None
        while True:
            num = ask_int("  Player number (1-999)", 1, 999, random.choice([x for x in range(1, 457) if x not in used]))
            if num not in used:
                used.add(num)
                break
            print("  that number is taken")
        traits = {}
        for title, names in GROUPS:
            print(f"  {title}:")
            for t in names:
                traits[t] = ask_int(f"    {t}", 0, 10, 5)
        entry = {"number": num, "traits": traits}
        if name:
            entry = {"name": name, **entry}
        agents.append(entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"agents": agents}, f, indent=2)
    print(f"\nSaved {n} agents to {path}. Run a game with:  python red_light_green_light.py --agents {path}")


if __name__ == "__main__":
    main()
