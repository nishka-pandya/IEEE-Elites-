"""Start everything with one command:

    python launch.py --roster agents.json --tournament spartan          # Haiku agents
    python launch.py --roster agents.json --tournament test --mock      # free test run, no API calls

What it does:
  1. starts the game server in this window (localhost only),
  2. opens ONE NEW TERMINAL PER AGENT (Windows console / macOS Terminal / Linux terminal),
  3. opens the spectator UI in your browser.

Agents are read from the tournament's frozen roster (tournaments/<name>/roster.json), so
re-running the same --tournament resumes with exactly the same agents and personalities.
Any option this script doesn't know (e.g. --speed 2, --homeroom-rounds 4) is passed to the server.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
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


def write_env_file(path: str):
    """Terminals opened on macOS/Linux don't always inherit this window's environment variables,
    so the API key is handed over in a private file (only your user can read it)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"ANTHROPIC_API_KEY={key}\n")
        if os.environ.get("SQUID_MODEL"):
            f.write(f"SQUID_MODEL={os.environ['SQUID_MODEL']}\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def open_terminal(title: str, cmd: list[str], log_path: str | None) -> subprocess.Popen | None:
    """Open `cmd` in a new terminal window. Returns a Popen if we can track it, else None."""
    if log_path:                                       # --no-terminals: background process + log file
        return subprocess.Popen(cmd, cwd=ROOT, stdout=open(log_path, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    if os.name == "nt":
        return subprocess.Popen(cmd, cwd=ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE)
    line = f"cd {shlex.quote(ROOT)} && {shlex.join(cmd)}"
    if sys.platform == "darwin":
        script = line.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{script}"',
                          "-e", 'tell application "Terminal" to activate'])
        return None
    for term, args in (("gnome-terminal", ["--title", title, "--", "bash", "-c", line]),
                       ("konsole", ["--new-tab", "-p", f"tabtitle={title}", "-e", "bash", "-c", line]),
                       ("xfce4-terminal", ["--title", title, "-x", "bash", "-c", line]),
                       ("x-terminal-emulator", ["-T", title, "-e", "bash", "-c", line]),
                       ("xterm", ["-T", title, "-e", "bash", "-c", line])):
        if shutil.which(term):
            return subprocess.Popen([term, *args], cwd=ROOT)
    return False   # no terminal found


def main():
    p = argparse.ArgumentParser(description="Launch the server, one terminal per agent, and the UI.",
                                epilog="Unknown options are passed to the server (see: python -m server --help).")
    p.add_argument("--roster", default="agents.json", help="agents file (used the first time a tournament starts)")
    p.add_argument("--tournament", default="spartan")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--mock", action="store_true", help="agents make no API calls (free test run)")
    p.add_argument("--model", default=None, help="model for the agents (default claude-haiku-5-5)")
    p.add_argument("--debug", action="store_true", help="agents write full API transcripts to logs/")
    p.add_argument("--thinking", action="store_true", help="turn on Haiku's thinking for the agents")
    p.add_argument("--no-terminals", action="store_true", help="run agents in the background, output in logs/agent_*.log")
    p.add_argument("--no-browser", action="store_true")
    args, server_extra = p.parse_known_args()

    state_file = os.path.join(ROOT, "tournaments", args.tournament, "state.json")
    is_finished = False
    if os.path.exists(state_file):
        try:
            with open(state_file, encoding="utf-8") as f:
                is_finished = json.load(f).get("next_phase", 0) >= 5
        except Exception:
            pass

    if not args.mock and not is_finished and not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set. Set it first, or add --mock for a free test run.\n"
                         "  Windows:     set ANTHROPIC_API_KEY=sk-ant-...\n"
                         "  PowerShell:  $env:ANTHROPIC_API_KEY=\"sk-ant-...\"\n"
                         "  Mac/Linux:   export ANTHROPIC_API_KEY=sk-ant-...")

    url = f"http://127.0.0.1:{args.port}"
    server_cmd = [sys.executable, "-m", "server", "--tournament", args.tournament, "--port", str(args.port)]
    if not os.path.exists(os.path.join(ROOT, "tournaments", args.tournament, "roster.json")):
        server_cmd += ["--roster", args.roster]
    server_cmd += server_extra
    print(f"Starting server: {shlex.join(server_cmd)}")
    server = subprocess.Popen(server_cmd, cwd=ROOT)
    procs = []
    try:
        if "--setup" in server_extra and not args.no_browser:
            webbrowser.open(url)
            print(f"\nPre-Game Setup open in browser: {url}\nChoose 'New Run' or 'Load Replay' in the browser UI...\n")
        state = wait_for_server(url, server)
        while not state.get("ready", True):
            time.sleep(0.5)
            state = wait_for_server(url, server)
        agents = state["roster"]
        st_path = os.path.join(ROOT, "tournaments", state.get("tournament", args.tournament), "state.json")
        if os.path.exists(st_path):
            try:
                with open(st_path, encoding="utf-8") as f:
                    if json.load(f).get("next_phase", 0) >= 5:
                        print("Loaded finished replay! Use the browser Replay Bar (▶ Replay / Slider) to watch.")
                        server.wait()
                        return
            except Exception:
                pass
        print(f"Server is up. Opening {len(agents)} agent terminal(s)...")
        os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
        env_file = os.path.join(ROOT, "tournaments", args.tournament, ".agent_env")
        if not args.mock and os.name != "nt" and not args.no_terminals:
            write_env_file(env_file)
        no_term = args.no_terminals
        for a in agents:
            cmd = [sys.executable, "-m", "agent", "--id", str(a["number"]), "--server", f"ws://127.0.0.1:{args.port}/ws/agent"]
            if args.mock:
                cmd.append("--mock")
            if args.model:
                cmd += ["--model", args.model]
            if args.debug:
                cmd.append("--debug")
            if args.thinking:
                cmd.append("--thinking")
            if not no_term:
                cmd.append("--hold")
                if os.path.exists(env_file):
                    cmd += ["--env-file", env_file]
            log = os.path.join(ROOT, "logs", f"agent_{a['short']}.log") if no_term else None
            res = open_terminal(f"Agent {a['short']} · {a['name']}", cmd, log)
            if res is False:
                print("No terminal program found; running agents in the background instead (logs/agent_*.log).")
                no_term = True
                cmd = [c for c in cmd if c != "--hold"]
                res = open_terminal("", cmd, os.path.join(ROOT, "logs", f"agent_{a['short']}.log"))
            if res:
                procs.append(res)
            time.sleep(0.15)
        if not args.no_browser:
            webbrowser.open(url)
        print(f"\nSpectator UI: {url}\nPress Ctrl+C here to stop the server (agent windows close when the tournament ends).\n")
        server.wait()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        if server.poll() is None:
            server.terminate()
        for pr in procs:
            if args.no_terminals and pr.poll() is None:
                pr.terminate()


if __name__ == "__main__":
    main()
