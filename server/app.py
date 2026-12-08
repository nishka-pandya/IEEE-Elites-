"""FastAPI app: agent WebSocket, spectator WebSocket, Pre-Game Setup API, and the web UI, all on one port.

The server also starts the agent processes: when you press Start in the character creator, one
process (terminal window) per player is launched with the personality you built.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import roster as roster_mod
from .director import Director, SetupPlaceholder
from .spawner import AgentSpawner
from .traits import COMM_TRAITS, PERSONALITY_TRAITS, TRAIT_NAMES, TRAITS

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
ROOT = os.path.dirname(WEB_DIR)


def create_app(director, base_args=None) -> FastAPI:
    app = FastAPI(title="Agentic Squid Game")
    base_args = base_args or director.args
    spawner = AgentSpawner(base_args.port, terminals=not getattr(base_args, "no_terminals", False))
    defaults = {"brain": "mock" if getattr(base_args, "agent_mock", False) else "haiku",
                "thinking": bool(getattr(base_args, "agent_thinking", False)),
                "model": getattr(base_args, "agent_model", None) or os.environ.get("SQUID_MODEL") or "claude-haiku-5-5",
                "has_api_key": bool(os.environ.get("ANTHROPIC_API_KEY"))}
    state = {"director": director, "task": None, "brain": defaults["brain"], "thinking": defaults["thinking"]}

    # ------------------------------------------------------------------ running a director
    def start(d):
        async def guarded():
            try:
                await d.run()
            except asyncio.CancelledError:
                pass
            except SystemExit as e:
                print(f"[director] stopped: {e}")
                d.ui.event("system", f"Tournament stopped: {e}", color="#eb3c3c")
            except Exception as e:
                import traceback
                traceback.print_exc()
                d.ui.event("system", f"ENGINE ERROR: {e}", color="#eb3c3c")
        state["director"] = d
        state["task"] = asyncio.create_task(guarded())

    async def stop_current(stop_agents: bool):
        """Stop the running tournament (if any) and, if asked, the agent processes it was using."""
        task = state["task"]
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if stop_agents:
            old = state["director"]
            try:
                await asyncio.wait_for(old.hub.broadcast({"type": "shutdown"}), 2)
            except Exception:
                pass
            await asyncio.to_thread(spawner.stop_all)

    def spawn_for(d, profiles):
        if getattr(base_args, "no_spawn", False):
            print("[server] --no-spawn: start the agent processes yourself.")
            return
        spawner.spawn(profiles, d.tdir, mock=state["brain"] == "mock", model=getattr(base_args, "agent_model", None),
                      debug=getattr(base_args, "agent_debug", False), thinking=state["thinking"])

    # ------------------------------------------------------------------ lifecycle
    @app.on_event("startup")
    async def _start():
        loop = asyncio.get_running_loop()

        def notify_shutdown():          # called from the Ctrl+C handler: tell agents to close their windows
            print("[server] Shutting down: telling agents to close.")
            if loop.is_running():
                asyncio.run_coroutine_threadsafe(state["director"].hub.broadcast({"type": "shutdown"}), loop)
        app.state.notify_shutdown = notify_shutdown
        d = state["director"]
        start(d)
        if isinstance(d, SetupPlaceholder):
            print("[server] Pre-Game Setup: create your players in the browser, then press Start.")
        elif d.mode != "replay" and not d.finished:
            await asyncio.to_thread(spawn_for, d, d.profiles)   # agents file / resume: start agents now

    @app.on_event("shutdown")
    async def _stop():
        try:
            await asyncio.wait_for(state["director"].hub.broadcast({"type": "shutdown"}), 2)
        except Exception:
            pass
        await asyncio.to_thread(spawner.stop_all)

    # ------------------------------------------------------------------ sockets
    @app.websocket("/ws/agent")
    async def agent_ws(ws: WebSocket):
        await state["director"].hub.handle(ws)

    @app.websocket("/ws/watch")
    async def watch_ws(ws: WebSocket):
        await state["director"].ui.handle(ws)

    # ------------------------------------------------------------------ API
    @app.get("/api/state")
    async def api_state():
        d = state["director"]
        return JSONResponse({
            "ready": not isinstance(d, SetupPlaceholder),
            "tournament": d.name, "mode": d.mode, "finished": d.finished,
            "header": d.ui.header, "view": d.ui.view, "roster": d.ui.roster, "phases": d.ui.phases,
            "connected": d.hub.connected(), "defaults": {**defaults, "brain": state["brain"], "thinking": state["thinking"]},
        })

    @app.get("/api/traits")
    async def api_traits():
        """The exact behaviour text each trait value gives an agent (low 0-3 / medium 4-6 / high 7-10)."""
        return JSONResponse({"order": TRAIT_NAMES, "personality": PERSONALITY_TRAITS, "communication": COMM_TRAITS,
                             "text": {t: list(lines) for t, lines in TRAITS.items()},
                             "icons": roster_mod.ICONS, "colors": roster_mod.COLORS, "max_agents": roster_mod.MAX_AGENTS})

    @app.get("/api/presets")
    async def api_presets():
        """The example cast from agents.json, for the 'Load example cast' button."""
        path = os.path.join(ROOT, "agents.json")
        try:
            return JSONResponse({"agents": roster_mod.parse_agents_file(path)})
        except (OSError, SystemExit, ValueError) as e:
            return JSONResponse({"agents": [], "error": str(e)})

    @app.get("/api/tournaments")
    async def api_tournaments():
        tdir = getattr(base_args, "tournaments_dir", "tournaments")
        items = []
        if os.path.isdir(tdir):
            for name in sorted(os.listdir(tdir)):
                p = os.path.join(tdir, name)
                if not os.path.isdir(p):
                    continue
                finished, winner = False, None
                try:
                    with open(os.path.join(p, "state.json"), encoding="utf-8") as f:
                        st = json.load(f)
                    finished, winner = st.get("next_phase", 0) >= 5, st.get("winner")
                except Exception:
                    pass
                items.append({"name": name, "finished": finished, "winner": winner})
        return JSONResponse({"tournaments": items})

    @app.post("/api/setup")
    async def api_setup(req: Request):
        """Start a new tournament with the players built in the browser, or load a saved replay."""
        body = await req.json()
        mode = body.get("mode", "new")
        old = state["director"]
        a = copy.copy(base_args)
        a.roster, a.players, a.setup = None, None, False

        if mode == "replay":
            name = str(body.get("tournament") or "").strip()
            if not name:
                return JSONResponse({"error": "Pick a saved tournament."}, status_code=400)
            a.tournament, a.mode = name, "replay"
            await stop_current(stop_agents=True)
            try:
                nd = Director(a, ui=old.ui)
            except SystemExit as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            start(nd)
            return JSONResponse({"ok": True, "mode": "replay", "tournament": nd.name})

        # ---- new tournament from the character creator
        try:
            profiles = roster_mod.profiles_from_setup(body.get("agents"))
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        brain = "mock" if body.get("brain") == "mock" else "haiku"
        if brain == "haiku" and not os.environ.get("ANTHROPIC_API_KEY"):
            return JSONResponse({"error": "ANTHROPIC_API_KEY is not set where the server runs. Set it and restart the "
                                          "server, or choose Mock agents (free test)."}, status_code=400)
        if not isinstance(old, SetupPlaceholder) and not old.finished and old.mode != "replay":
            if not body.get("force"):
                return JSONResponse({"error": "A tournament is still running. Starting a new one stops it.",
                                     "confirm": True}, status_code=409)
        state["brain"], state["thinking"] = brain, bool(body.get("thinking"))
        a.mode = "new"
        a.tournament = "".join(c for c in str(body.get("tournament") or "showcase") if c.isalnum() or c in "-_")[:40] or "showcase"
        a.homeroom_rounds = max(2, min(6, int(body.get("homeroom_rounds", a.homeroom_rounds))))
        a.speed = max(0.25, min(8.0, float(body.get("speed", a.speed))))
        a.hide_secrets = bool(body.get("hide_secrets", a.hide_secrets))
        await stop_current(stop_agents=True)                    # old cast closes its windows
        nd = Director(a, ui=old.ui, profiles=profiles)
        start(nd)
        await asyncio.to_thread(spawn_for, nd, nd.profiles)     # one terminal per player you built
        return JSONResponse({"ok": True, "mode": "new", "tournament": nd.name, "players": len(profiles),
                             "brain": brain})

    @app.post("/api/new")
    async def new_round():
        """Another tournament with the SAME agents (only after the current one has finished)."""
        d = state["director"]
        if isinstance(d, SetupPlaceholder) or d.mode == "replay":
            return JSONResponse({"error": "Nothing to repeat here. Use ⚙ Setup to start a tournament."}, status_code=409)
        if not d.finished:
            return JSONResponse({"error": "The current tournament is still running."}, status_code=409)
        nd = d.new_round()
        await nd.hub.broadcast({"type": "phase", "slug": "lobby", "title": f"NEW ROUND: {nd.name}"})
        start(nd)
        return JSONResponse({"tournament": nd.name})

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(WEB_DIR, "index.html"))

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
