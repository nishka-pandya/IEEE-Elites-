"""Connections: agent processes (/ws/agent) and spectator browsers (/ws/watch).

AgentHub.ask() sends one decision request to one agent process and waits for
its answer without blocking the server (async). A missed deadline, a dropped
connection or an error all return None, and the caller uses its safe default.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid

from starlette.websockets import WebSocket, WebSocketDisconnect

PROTOCOL = 1


class _Conn:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.lock = asyncio.Lock()      # one send at a time per socket

    async def send(self, msg: dict):
        async with self.lock:
            await self.ws.send_text(json.dumps(msg, default=str))


class AgentHub:
    def __init__(self, profiles: list[dict], deadline: float, on_change=None, log=print):
        self.profiles = {p["id"]: p for p in profiles}
        self.conns: dict[str, _Conn] = {}
        self.pending: dict[str, tuple[str, asyncio.Future]] = {}
        self.deadline = deadline
        self.on_change = on_change or (lambda: None)
        self.log = log
        self.welcome_extra = {}

    def connected(self) -> list[str]:
        return list(self.conns)

    async def handle(self, ws: WebSocket):
        await ws.accept()
        try:
            hello = json.loads(await ws.receive_text())
        except Exception:
            await ws.close()
            return
        aid = str(hello.get("agent_id", ""))
        if hello.get("type") != "hello" or aid not in self.profiles:
            await ws.send_text(json.dumps({"type": "error", "error": f"unknown agent '{aid}'. Known: {sorted(self.profiles)}"}))
            await ws.close()
            return
        if aid in self.conns:
            await ws.send_text(json.dumps({"type": "error", "error": f"{aid} is already connected from another process"}))
            await ws.close()
            return
        conn = _Conn(ws)
        self.conns[aid] = conn
        await conn.send({"type": "welcome", "protocol": PROTOCOL, "profile": self.profiles[aid], **self.welcome_extra})
        self.log(f"[hub] {aid} connected ({len(self.conns)}/{len(self.profiles)})")
        self.on_change()
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "response":
                    entry = self.pending.get(msg.get("req_id"))
                    if entry and entry[0] == aid and not entry[1].done():
                        entry[1].set_result(msg)
        except (WebSocketDisconnect, RuntimeError, json.JSONDecodeError):
            pass
        finally:
            if self.conns.get(aid) is conn:
                del self.conns[aid]
            for rid, (owner, fut) in list(self.pending.items()):
                if owner == aid and not fut.done():
                    fut.set_result(None)            # caller falls back to its default
            self.log(f"[hub] {aid} disconnected")
            self.on_change()

    async def wait_for_all(self, ids, report=None):
        last = -1
        while True:
            missing = [i for i in ids if i not in self.conns]
            if not missing:
                return
            if len(missing) != last and report:
                report(missing)
                last = len(missing)
            await asyncio.sleep(0.25)

    async def ask(self, aid: str, payload: dict, deadline: float | None = None) -> dict | None:
        """Send a request; return the agent's response message, or None (timeout/disconnect)."""
        deadline = deadline or self.deadline
        t_end = time.time() + deadline
        while aid not in self.conns and time.time() < t_end:   # brief grace period for reconnects
            await asyncio.sleep(0.25)
        conn = self.conns.get(aid)
        if conn is None:
            return None
        rid = uuid.uuid4().hex[:12]
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = (aid, fut)
        try:
            await conn.send({"type": "request", "req_id": rid, "deadline_s": round(t_end - time.time(), 1), **payload})
            return await asyncio.wait_for(fut, max(1.0, t_end - time.time()))
        except (asyncio.TimeoutError, RuntimeError, WebSocketDisconnect):
            return None
        finally:
            self.pending.pop(rid, None)

    async def send(self, aid: str, msg: dict):
        conn = self.conns.get(aid)
        if conn:
            try:
                await conn.send(msg)
            except Exception:
                pass

    async def broadcast(self, msg: dict):
        await asyncio.gather(*(self.send(a, msg) for a in list(self.conns)))


class Spectators:
    """Browsers watching the game. Keeps the latest view + feed so late joiners catch up."""

    def __init__(self, recorder=None, feed_keep: int = 600):
        self.clients: set[_Conn] = set()
        self.feed: list[dict] = []
        self.feed_keep = feed_keep
        self.view: dict = {"type": "lobby"}
        self.header = {"title": "LOBBY", "banner": "", "sub": "", "pot": 0, "phase": "lobby"}
        self.roster: list[dict] = []
        self.phases: list[dict] = []
        self.recorder = recorder
        self.seq = 0

    async def handle(self, ws: WebSocket):
        await ws.accept()
        conn = _Conn(ws)
        self.clients.add(conn)
        try:
            await conn.send({"type": "snapshot", "header": self.header, "view": self.view, "roster": self.roster,
                             "phases": self.phases, "feed": self.feed[-self.feed_keep:]})
            while True:
                await ws.receive_text()       # spectators don't send anything we need
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self.clients.discard(conn)

    def _broadcast(self, msg: dict):
        for c in list(self.clients):
            asyncio.create_task(self._safe_send(c, msg))

    async def _safe_send(self, c: _Conn, msg: dict):
        try:
            await c.send(msg)
        except Exception:
            self.clients.discard(c)

    # ---- API used by the games
    def event(self, kind: str, text: str, who=None, private: bool = False, channel: str = "public", **data):
        """kind: system | chat | reason. private=True: agents never see it (spectators only)."""
        self.seq += 1
        e = {"seq": self.seq, "t": round(time.time(), 2), "phase": self.header.get("phase"), "kind": kind,
             "text": str(text), "who": getattr(who, "id", who), "private": private, "channel": channel, **data}
        self.feed.append(e)
        if len(self.feed) > self.feed_keep * 2:
            del self.feed[:-self.feed_keep]
        if self.recorder:
            self.recorder.log_event(e)
        self._broadcast({"type": "event", "event": e})
        who_s = f"{who.short} " if hasattr(who, "short") else ""
        tag = f"[{channel}] " if channel != "public" else ""
        if kind != "reason":
            print(f"  {who_s}{tag}{text}"[:220])

    def set_view(self, view: dict):
        self.view = view
        self._broadcast({"type": "view", "view": view})

    def set_header(self, **kw):
        self.header.update(kw)
        self._broadcast({"type": "header", "header": self.header})

    def set_roster(self, roster: list[dict]):
        self.roster = roster
        self._broadcast({"type": "roster", "roster": roster})

    def set_phases(self, phases: list[dict]):
        self.phases = phases
        self._broadcast({"type": "phases", "phases": phases})
