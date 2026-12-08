"""Start the game with one command:

    python launch.py                      # opens the browser: build your players, press Start
    python launch.py --mock               # same, with "Mock agents (free test)" pre-selected
    python launch.py --replay             # just watch the newest saved tournament

The browser's Pre-Game Setup is a character creator: add up to 12 players, customise their
personality sliders and face, or generate random ones, then press Start. The SERVER then
opens one terminal per player (Claude Haiku, or mock agents for a free test).

Advanced:
    python launch.py --roster agents.json   # skip the creator and start right away with an agents file
    python launch.py --resume               # continue the newest unfinished tournament after a crash
Any option this script doesn't know (e.g. --speed 2, --homeroom-rounds 4) is passed to the server.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))


def wait_for_server(url: str, proc: subprocess.Popen, timeout: float = 30) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise SystemExit("The server exited during startup (see the messages above).")
        try:
            return json.load(urllib.request.urlopen(f"{url}/api/state", timeout=2))
        except Exception:
            time.sleep(0.4)
    raise SystemExit("The server did not start in time.")


def main():
    p = argparse.ArgumentParser(description="Start the server and open the browser (the server starts the agents).",
                                epilog="Unknown options are passed to the server (see: python -m server --help).")
    p.add_argument("--roster", default=None, help="skip the character creator: start right away with this agents file")
    p.add_argument("--tournament", default="spartan", help="tournament name (used with --roster / --resume / --replay)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="continue the newest UNFINISHED tournament (after a crash)")
    mode.add_argument("--replay", nargs="?", const="", metavar="NAME",
                      help="just watch a saved tournament (default: the newest one of --tournament); no agents, no API")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--mock", action="store_true", help="pre-select mock agents (no API calls, free test run)")
    p.add_argument("--model", default=None, help="model for the agents (default claude-haiku-5-5)")
    p.add_argument("--debug", action="store_true", help="agents write full API transcripts to logs/")
    p.add_argument("--thinking", action="store_true", help="pre-select Haiku thinking")
    p.add_argument("--no-terminals", action="store_true", help="run agents in the background, output in logs/agent_*.log")
    p.add_argument("--no-browser", action="store_true")
    args, server_extra = p.parse_known_args()

    replay = args.replay is not None
    run_mode = ("replay" if args.replay else "replay-latest") if replay else ("resume" if args.resume else "new")
    if replay and args.replay:
        args.tournament = args.replay
    if not args.mock and not replay and not os.environ.get("ANTHROPIC_API_KEY"):
        print("Note: ANTHROPIC_API_KEY is not set, so only Mock agents (free test) will work.\n"
              "  To use Claude Haiku agents, stop this (Ctrl+C), set the key, and start again:\n"
              "    Windows:     set ANTHROPIC_API_KEY=sk-ant-...\n"
              "    PowerShell:  $env:ANTHROPIC_API_KEY=\"sk-ant-...\"\n"
              "    Mac/Linux:   export ANTHROPIC_API_KEY=sk-ant-...\n")

    url = f"http://127.0.0.1:{args.port}"
    server_cmd = [sys.executable, "-m", "server", "--tournament", args.tournament, "--port", str(args.port),
                  "--mode", run_mode]
    if args.roster:
        server_cmd += ["--roster", args.roster]
    if args.mock:
        server_cmd.append("--agent-mock")
    if args.model:
        server_cmd += ["--agent-model", args.model]
    if args.debug:
        server_cmd.append("--agent-debug")
    if args.thinking:
        server_cmd.append("--agent-thinking")
    if args.no_terminals:
        server_cmd.append("--no-terminals")
    server_cmd += server_extra
    print(f"Starting server: {shlex.join(server_cmd)}")
    server = subprocess.Popen(server_cmd, cwd=ROOT)
    try:
        state = wait_for_server(url, server)
        if not args.no_browser:
            webbrowser.open(url)
        if replay:
            print(f"\nReplay of '{state.get('tournament')}' (read-only, no agents): {url}")
        elif not state.get("ready"):
            print(f"\nPre-Game Setup is open in your browser: {url}\n"
                  "Create your players (or press 🎲 Random), then press Start. The agent terminals open by themselves.")
        else:
            print(f"\nTournament '{state.get('tournament')}' started: {url}")
        print("When a tournament ends, click '↻ New' to play again with the same agents, or ⚙ Setup for a new cast.\n"
              "Press Ctrl+C here to stop the server (the agent windows close too).\n")
        server.wait()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        try:                            # Ctrl+C reached the server too: let it shut down cleanly
            server.wait(timeout=8)      # (it tells the agents to close and stops their processes)
        except subprocess.TimeoutExpired:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
        print("Server and agents stopped.")


if __name__ == "__main__":
    main()
