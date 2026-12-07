"""FastAPI app: agent WebSocket, spectator WebSocket and the web UI, all on one port."""
from __future__ import annotations

import asyncio
import os

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def create_app(director) -> FastAPI:
    app = FastAPI(title="Agentic Squid Game")
    state = {"task": None, "director": director}     # the director is replaced when a new round starts

    def start(d):
        async def guarded():
            try:
                await d.run()
            except SystemExit as e:
                print(f"[director] stopped: {e}")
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
        start(state["director"])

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
        return JSONResponse({"tournament": d.name, "mode": d.mode, "finished": d.finished,
                             "header": d.ui.header, "view": d.ui.view, "roster": d.ui.roster,
                             "phases": d.ui.phases, "connected": d.hub.connected()})

    @app.post("/api/new")
    async def new_round():
        """Start another tournament with the same agents (only after the current one has finished)."""
        d = state["director"]
        if d.mode == "replay":
            return JSONResponse({"error": "This server is in replay mode. Start a new game with launch.py."}, status_code=409)
        if not d.finished:
            return JSONResponse({"error": "The current tournament is still running."}, status_code=409)
        nd = d.new_round()
        state["director"] = nd
        await nd.hub.broadcast({"type": "phase", "slug": "lobby", "title": f"NEW ROUND: {nd.name}"})
        start(nd)
        return JSONResponse({"tournament": nd.name})

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(WEB_DIR, "index.html"))

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app