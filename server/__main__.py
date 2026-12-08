"""python -m server                                   # opens the Pre-Game Setup / character creator in the browser
   python -m server --roster agents.json --tournament x # skip setup: start straight away with an agents file

Starts the game server (agents + spectators + UI on one port, localhost only). The server also starts
the agent processes (one terminal each) for the players you create."""
import argparse
import os

import uvicorn

from .app import create_app
from .director import Director, SetupPlaceholder


def main():
    p = argparse.ArgumentParser(description="Agentic Squid Game server")
    p.add_argument("--roster", default=None,
                   help="skip the browser setup and start straight away with this agents file (e.g. agents.json)")
    p.add_argument("--tournament", default="spartan",
                   help="tournament name; new rounds go to tournaments/<name>/, <name>-2, <name>-3, ...")
    p.add_argument("--mode", choices=["new", "resume", "replay", "replay-latest"], default="new",
                   help="new (default): always start a fresh round, never touching old ones; "
                        "resume: continue the newest unfinished round of this name; replay: view a saved tournament")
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
    p.add_argument("--setup", action="store_true", help=argparse.SUPPRESS)   # old flag: setup is now the default
    # how the server starts agent processes (the setup screen can change brain/thinking per tournament)
    p.add_argument("--agent-mock", action="store_true", help="default to mock agents (no API calls)")
    p.add_argument("--agent-model", default=None, help="model for the agents (default claude-haiku-5-5)")
    p.add_argument("--agent-debug", action="store_true", help="agents write full API transcripts to logs/")
    p.add_argument("--agent-thinking", action="store_true", help="default to Haiku thinking on")
    p.add_argument("--no-terminals", action="store_true", help="run agents in the background (logs/agent_*.log)")
    p.add_argument("--no-spawn", action="store_true", help="don't start agent processes (start them yourself)")
    args = p.parse_args()
    if args.roster or args.mode != "new":
        director = Director(args)              # agents file / resume / replay: start right away
    else:
        director = SetupPlaceholder(args)      # wait for the character creator in the browser
    print(f"[server] UI:     http://{args.host}:{args.port}/")
    print(f"[server] Agents: ws://{args.host}:{args.port}/ws/agent")
    app = create_app(director, args)
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning", ws_max_size=8 * 2**20)
    server = _Server(config, app)
    server.run()


class _Server(uvicorn.Server):
    """On Ctrl+C, first tell every agent to close, then shut down as usual."""

    def __init__(self, config, app):
        super().__init__(config)
        self._app = app

    def handle_exit(self, sig, frame):
        notify = getattr(self._app.state, "notify_shutdown", None)
        if notify and not self.should_exit:
            notify()
        super().handle_exit(sig, frame)


if __name__ == "__main__":
    main()