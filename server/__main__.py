"""python -m server --roster agents.json --tournament spartan

Starts the game server (agents + spectators + UI on one port, localhost only)."""
import argparse
import os

import uvicorn

from .app import create_app
from .director import Director


def main():
    p = argparse.ArgumentParser(description="Agentic Squid Game server")
    p.add_argument("--roster", default=None, help="agents file (only read the FIRST time a tournament starts)")
    p.add_argument("--tournament", default="spartan", help="tournament name; files go to tournaments/<name>/")
    p.add_argument("--tournaments-dir", default="tournaments")
    p.add_argument("--players", type=int, default=None, help="use only the first N agents from the roster file")
    p.add_argument("--host", default="127.0.0.1", help="localhost only by default")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--deadline", type=float, default=90, help="seconds an agent has to answer a request")
    p.add_argument("--speed", type=float, default=1.0, help="pause multiplier for the UI (2 = twice as fast)")
    p.add_argument("--homeroom-rounds", type=int, default=5)
    p.add_argument("--slots", type=int, default=None, help="RLGL finish slots (default: number of players)")
    p.add_argument("--hide-secrets", action="store_true", help="records leave out secret actions")
    p.add_argument("--history-chars", type=int, default=24000)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--start-delay", type=float, default=2.0)
    p.add_argument("--intermission", type=float, default=4.0, help="seconds between phases")
    p.add_argument("--setup", action="store_true", help="wait for browser Pre-Game Setup screen before starting")
    args = p.parse_args()
    director = Director(args)
    print(f"[server] UI:     http://{args.host}:{args.port}/")
    print(f"[server] Agents: ws://{args.host}:{args.port}/ws/agent")
    uvicorn.run(create_app(director, args), host=args.host, port=args.port, log_level="warning", ws_max_size=8 * 2**20)


if __name__ == "__main__":
    main()
