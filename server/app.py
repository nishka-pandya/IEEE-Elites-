"""FastAPI app: agent WebSocket, spectator WebSocket, Pre-Game Setup API, and the web UI, all on one port."""
from __future__ import annotations

import asyncio
import copy
import json
import os

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .director import Director

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def create_app(director, base_args=None) -> FastAPI:
    app = FastAPI(title="Agentic Squid Game")
    state = {"director": director, "task": None, "ready": not getattr(base_args, "setup", False)}

    async def _launch_director(d):
        if state["task"] and not state["task"].done():
            state["task"].cancel()
            try:
                await state["task"]
            except asyncio.CancelledError:
                pass
        state["director"] = d
        state["ready"] = True

        async def guarded():
            try:
                await d.run()
            except asyncio.CancelledError:
                pass
            except SystemExit as e:
                print(f"[director] stopped: {e}")
                d.ui.event("system", f"Tournament stopped: {e}", color="#eb3c3c")
                d.ui.event("system", f"Tournament stopped: {e}", color="#eb3c3c")
            except Exception as e:
                import traceback
                traceback.print_exc()
                d.ui.event("system", f"ENGINE ERROR: {e}", color="#eb3c3c")

        state["task"] = asyncio.create_task(guarded())

    @app.on_event("startup")
    async def _start():
        loop = asyncio.get_running_loop()

        def notify_shutdown():          # called from the Ctrl+C handler: tell agents to close their windows
            print("[server] Shutting down: telling agents to close.")
            asyncio.run_coroutine_threadsafe(
                state["director"].hub.broadcast({"type": "shutdown"}), loop) if loop.is_running() else None
        app.state.notify_shutdown = notify_shutdown
        if state["ready"]:
            await _launch_director(director)
        else:
            director.ui.set_header(phase="lobby", title="PRE-GAME SETUP",
                                   banner="Configure match settings in the browser",
                                   sub="Choose New Run or Load Previous Replay")


    @app.on_event("shutdown")
    async def _stop():
        try:
            await asyncio.wait_for(state["director"].hub.broadcast({"type": "shutdown"}), 2)
        except Exception:
            pass

    @app.websocket("/ws/agent")
    async def agent_ws(ws: WebSocket):
        await state["director"].hub.handle(ws)

    @app.websocket("/ws/watch")
    async def watch_ws(ws: WebSocket):
        await state["director"].ui.handle(ws)

    @app.get("/api/state")
    async def api_state():
        d = state["director"]
        return JSONResponse({
            "ready": state["ready"],
            "tournament": getattr(d, "name", d.args.tournament),
            "mode": getattr(d, "mode", "new"),
            "finished": getattr(d, "finished", False),
            "header": d.ui.header,
            "view": d.ui.view,
            "roster": d.ui.roster,
            "phases": d.ui.phases,
            "connected": d.hub.connected(),
        })

    @app.get("/api/tournaments")
    async def api_tournaments():
        tdir = getattr(base_args, "tournaments_dir", "tournaments")
        items = []
        if os.path.isdir(tdir):
            for name in sorted(os.listdir(tdir)):
                p = os.path.join(tdir, name)
                if not os.path.isdir(p):
                    continue
                st_path = os.path.join(p, "state.json")
                finished, winner = False, None
                if os.path.exists(st_path):
                    try:
                        with open(st_path, encoding="utf-8") as f:
                            st = json.load(f)
                        finished = st.get("next_phase", 0) >= 5
                        winner = st.get("winner")
                    except Exception:
                        pass
                items.append({"name": name, "finished": finished, "winner": winner})
        return JSONResponse({"tournaments": items})

    @app.post("/api/setup")
    async def api_setup(req: Request):
        body = await req.json()
        mode = body.get("mode", "new")
        new_args = copy.copy(base_args) if base_args else copy.copy(state["director"].args)
        new_args.setup = False
        if mode == "replay":
            new_args.tournament = str(body.get("tournament") or new_args.tournament).strip()
            if hasattr(new_args, "mode"):
                new_args.mode = "replay"
        else:
            new_args.tournament = str(body.get("tournament") or "showcase_run").strip()
            if hasattr(new_args, "mode"):
                new_args.mode = "new"
            new_args.players = max(4, min(12, int(body.get("players", 8))))
            new_args.homeroom_rounds = max(2, min(6, int(body.get("homeroom_rounds", 5))))
            new_args.speed = float(body.get("speed", 1.0))
            new_args.hide_secrets = bool(body.get("hide_secrets", True))
            if not getattr(new_args, "roster", None):
                new_args.roster = "agents.json"
        old_clients = set(state["director"].ui.clients)
        new_dir = Director(new_args)
        new_dir.ui.clients = old_clients
        await _launch_director(new_dir)
        for c in list(old_clients):
            try:
                await c.send({
                    "type": "snapshot",
                    "header": new_dir.ui.header,
                    "view": new_dir.ui.view,
                    "roster": new_dir.ui.roster,
                    "phases": new_dir.ui.phases,
                    "feed": new_dir.ui.feed[-new_dir.ui.feed_keep:],
                    "frames": new_dir.ui.frames,
                })
            except Exception:
                pass
        return JSONResponse({"ok": True, "mode": mode, "tournament": getattr(new_dir, "name", new_args.tournament), "roster": new_dir.ui.roster})

    @app.post("/api/new")
    async def new_round():
        """Start another tournament with the same agents (only after the current one has finished)."""
        d = state["director"]
        if getattr(d, "mode", "new") == "replay":
            return JSONResponse({"error": "This server is in replay mode. Start a new game with launch.py."}, status_code=409)
        if not getattr(d, "finished", False):
            return JSONResponse({"error": "The current tournament is still running."}, status_code=409)
        nd = d.new_round()
        await nd.hub.broadcast({"type": "phase", "slug": "lobby", "title": f"NEW ROUND: {nd.name}"})
        await _launch_director(nd)
        return JSONResponse({"tournament": nd.name})

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(WEB_DIR, "index.html"))

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app