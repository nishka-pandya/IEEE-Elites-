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
    state = {"task": None}

    @app.on_event("startup")
    async def _start():
        async def guarded():
            try:
                await director.run()
            except SystemExit as e:
                print(f"[director] stopped: {e}")
                director.ui.event("system", f"Tournament stopped: {e}", color="#eb3c3c")
            except Exception as e:
                import traceback
                traceback.print_exc()
                director.ui.event("system", f"ENGINE ERROR: {e}", color="#eb3c3c")
        state["task"] = asyncio.create_task(guarded())

    @app.websocket("/ws/agent")
    async def agent_ws(ws: WebSocket):
        await director.hub.handle(ws)

    @app.websocket("/ws/watch")
    async def watch_ws(ws: WebSocket):
        await director.ui.handle(ws)

    @app.get("/api/state")
    async def api_state():
        return JSONResponse({"header": director.ui.header, "view": director.ui.view, "roster": director.ui.roster,
                             "phases": director.ui.phases, "connected": director.hub.connected()})

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(WEB_DIR, "index.html"))

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
