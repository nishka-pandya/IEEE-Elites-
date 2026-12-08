"""Starts and stops the agent processes for a tournament (one terminal window per agent).

The server owns this now: when you press Start in the browser, the agents you built
are started from here, and they are stopped when the server shuts down or a new
tournament with a different cast begins.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write_env_file(path: str):
    """Terminals opened on macOS/Linux don't always inherit this process's environment variables,
    so the API key is handed over in a private file (only your user can read it)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"ANTHROPIC_API_KEY={os.environ.get('ANTHROPIC_API_KEY', '')}\n")
        if os.environ.get("SQUID_MODEL"):
            f.write(f"SQUID_MODEL={os.environ['SQUID_MODEL']}\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def open_terminal(title: str, cmd: list[str], log_path: str | None):
    """Open `cmd` in a new terminal window. Returns a Popen (trackable), None (opened but untracked)
    or False (no terminal program found)."""
    if log_path:                                       # background process + log file
        return subprocess.Popen(cmd, cwd=ROOT, stdout=open(log_path, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    if os.name == "nt":
        return subprocess.Popen(cmd, cwd=ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE)
    line = f"cd {shlex.quote(ROOT)} && {shlex.join(cmd)}; exit"   # `exit` lets the terminal window close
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
    return False


class AgentSpawner:
    def __init__(self, port: int, terminals: bool = True):
        self.port = port
        self.terminals = terminals
        self.procs: list[subprocess.Popen] = []

    def spawn(self, profiles: list[dict], tdir: str, mock: bool, model: str | None = None,
              debug: bool = False, thinking: bool = False) -> int:
        """Start one agent process per profile. Returns how many were started."""
        os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
        env_file = os.path.join(tdir, ".agent_env")
        if not mock and os.name != "nt" and self.terminals:
            write_env_file(env_file)
        no_term = not self.terminals
        started = 0
        for p in profiles:
            cmd = [sys.executable, "-m", "agent", "--id", str(p["number"]),
                   "--server", f"ws://127.0.0.1:{self.port}/ws/agent",
                   "--exit-with-server", "--server-grace", "10"]          # close together with the server
            if mock:
                cmd.append("--mock")
            if model:
                cmd += ["--model", model]
            if debug:
                cmd.append("--debug")
            if thinking:
                cmd.append("--thinking")
            if not no_term:
                cmd.append("--hold")                 # only pauses if the agent hits an error you need to read
                if os.path.exists(env_file):
                    cmd += ["--env-file", env_file]
            log = os.path.join(ROOT, "logs", f"agent_{p['short']}.log") if no_term else None
            res = open_terminal(f"Agent {p['short']} · {p['name']}", cmd, log)
            if res is False:
                print("[spawner] No terminal program found; running agents in the background (logs/agent_*.log).")
                no_term = True
                cmd = [c for c in cmd if c != "--hold"]
                res = open_terminal("", cmd, os.path.join(ROOT, "logs", f"agent_{p['short']}.log"))
            if res:
                self.procs.append(res)
            started += 1
            time.sleep(0.1)
        print(f"[spawner] Started {started} agent process(es) ({'mock' if mock else (model or 'claude-haiku-5-5')}).")
        return started

    def stop_all(self, grace: float = 1.5):
        """Stop every agent process this server started (after they had a moment to close by themselves)."""
        live = [p for p in self.procs if p.poll() is None]
        if live:
            time.sleep(grace)
        for p in self.procs:
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass
        self.procs = []
