"""One agent = one process = one terminal.

    python -m agent --id 218                 # Haiku-powered agent for player 218
    python -m agent --id 218 --mock          # no API calls (plays the server's suggested move)

The agent connects to the game server over a WebSocket, receives decision
requests (system prompt + situation + one tool to call), asks Claude Haiku,
and sends the tool input back. All game logic and memory live on the server,
so an agent can crash and reconnect without losing anything.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
from datetime import datetime

import websockets

MODEL = os.environ.get("SQUID_MODEL", "claude-haiku-5-5")
DEFAULT_SERVER = "ws://127.0.0.1:8765/ws/agent"

# --------------------------------------------------------------------- terminal look
if os.name == "nt":
    os.system("")              # turns on ANSI colours in Windows consoles
RESET, DIM, BOLD = "\033[0m", "\033[2m", "\033[1m"
PINK, TEAL, GOLD, RED, GREEN = "\033[38;2;237;27;118m", "\033[38;2;36;159;156m", "\033[38;2;245;200;70m", "\033[38;2;235;60;60m", "\033[38;2;60;220;120m"


def hex_to_ansi(h: str) -> str:
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"\033[38;2;{r};{g};{b}m"


def set_title(title: str):
    if os.name == "nt":
        os.system(f"title {title}")
    else:
        sys.stdout.write(f"\033]0;{title}\007")
        sys.stdout.flush()


def say(text: str = "", color: str = ""):
    print(f"{color}{text}{RESET if color else ''}", flush=True)


# --------------------------------------------------------------------- the Haiku brain
class Brain:
    def __init__(self, args):
        self.args = args
        self.mock = args.mock
        self.client = None
        self.debug_path = None
        if not self.mock:
            import anthropic
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise SystemExit("ANTHROPIC_API_KEY is not set. Set it, or run with --mock.")
            self.client = anthropic.Anthropic(max_retries=4)
        if args.debug:
            os.makedirs("logs", exist_ok=True)
            self.debug_path = os.path.join("logs", f"agent_{args.id}_{datetime.now():%Y%m%d_%H%M%S}_debug.txt")

    def check_api(self):
        if self.mock:
            return
        try:
            self.client.messages.create(model=self.args.model, max_tokens=16,
                                        messages=[{"role": "user", "content": "Reply with OK."}],
                                        extra_body={"thinking": {"type": "disabled"}})
        except Exception as e:
            raise SystemExit(f"API check failed for model {self.args.model}: {type(e).__name__}: {e}\n"
                             "Check ANTHROPIC_API_KEY, your Console credits, and the model name (--model).")
        say(f"API OK ({self.args.model}, thinking off)", GREEN)

    def decide(self, req: dict) -> dict:
        """Blocking call (runs in a worker thread). Returns {"input": {...}} or {"error": "..."}."""
        if self.mock:
            time.sleep(random.uniform(0.05, 0.4))
            return {"input": req.get("mock") or {}}
        tool = req["tool"]
        kwargs = dict(
            model=self.args.model,
            max_tokens=6000 if self.args.thinking else 1024,
            # long, stable system prompt (personality + history + rules) is cached
            system=[{"type": "text", "text": req["system"], "cache_control": {"type": "ephemeral"}}],
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=[{"role": "user", "content": req["prompt"]}],
            extra_body={"thinking": {"type": "adaptive", "display": "summarized"}} if self.args.thinking
            else {"thinking": {"type": "disabled"}},
        )
        last = "unknown error"
        for attempt in range(3):
            t0 = time.time()
            try:
                resp = self.client.messages.create(**kwargs)
            except Exception as e:
                last = f"{type(e).__name__}: {str(e)[:200]}"
                self._debug(req, kwargs, None, last, time.time() - t0)
                time.sleep(2 + 2 * attempt)
                continue
            self._debug(req, kwargs, resp, None, time.time() - t0)
            if resp.stop_reason == "refusal":
                d = getattr(resp, "stop_details", None) or (getattr(resp, "model_extra", None) or {}).get("stop_details") or {}
                if not isinstance(d, dict):
                    d = {k: getattr(d, k, None) for k in ("category", "explanation")}
                last = f"REFUSED by API safety filter (category={d.get('category')}): {d.get('explanation') or ''}"
                if d.get("category") == "reasoning_extraction":
                    break
                continue
            block = next((b for b in resp.content if b.type == "tool_use"), None)
            if block is None:
                last = f"no tool call (stop_reason={resp.stop_reason})"
                continue
            out = dict(block.input)
            thought = " ".join(getattr(b, "thinking", "") or "" for b in resp.content if b.type == "thinking").strip()
            if thought and "confessional" in out:
                out["confessional"] = f"{out['confessional']}  [thinking] {thought}"
            return {"input": out}
        return {"error": last}

    def _debug(self, req, kwargs, resp, err, secs):
        if not self.debug_path:
            return
        lines = ["=" * 100, f"{datetime.now():%H:%M:%S}  phase={req.get('phase')} kind={req.get('kind')} ({secs:.1f}s)",
                 "-" * 30 + " SYSTEM", req["system"], "-" * 30 + " PROMPT", req["prompt"],
                 "-" * 30 + " TOOL", json.dumps(req["tool"], indent=1)]
        if err:
            lines += ["-" * 30 + " ERROR", err]
        else:
            u = getattr(resp, "usage", None)
            lines.append("-" * 30 + f" RESPONSE stop_reason={resp.stop_reason} "
                         f"in={getattr(u, 'input_tokens', '?')} out={getattr(u, 'output_tokens', '?')} "
                         f"cache_read={getattr(u, 'cache_read_input_tokens', '?')}")
            for b in resp.content:
                lines.append(f"[{b.type}] " + (json.dumps(b.input, ensure_ascii=False) if b.type == "tool_use"
                                               else str(getattr(b, "text", getattr(b, "thinking", "")))))
        with open(self.debug_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n\n")


# --------------------------------------------------------------------- connection loop
SERVER_STOPPING = {1001, 1012}   # "going away" / "service restart": the server is shutting down


def _close_code(e) -> int | None:
    rcvd = getattr(e, "rcvd", None)
    return getattr(rcvd, "code", None)


async def run(args) -> str:
    """Returns "ok" when the agent ends normally (server stopped or gone), "error" when something went wrong."""
    brain = Brain(args)
    await asyncio.to_thread(brain.check_api)
    profile = None
    give_up = time.time() + args.connect_timeout
    lost_since = None
    while True:
        try:
            async with websockets.connect(args.server, max_size=8 * 2**20, ping_interval=20, ping_timeout=60) as ws:
                await ws.send(json.dumps({"type": "hello", "agent_id": args.id}))
                sends = asyncio.Lock()

                async def reply(msg):
                    async with sends:
                        await ws.send(json.dumps(msg))

                async def handle(req):
                    t0 = time.time()
                    result = await asyncio.to_thread(brain.decide, req)
                    await reply({"type": "response", "req_id": req["req_id"], **result})
                    show_decision(req, result, time.time() - t0, profile)

                async for raw in ws:
                    msg = json.loads(raw)
                    t = msg.get("type")
                    if t == "welcome":
                        profile = msg["profile"]
                        show_welcome(profile, args)
                    elif t == "error":
                        say(f"Server refused connection: {msg.get('error')}", RED)
                        return "error"
                    elif t == "shutdown":
                        say("\nThe server is shutting down. Closing this agent.", GOLD)
                        return "ok"
                    elif t == "request":
                        asyncio.create_task(handle(msg))
                    elif t == "phase":
                        say(f"\n{'═' * 70}\n  PHASE: {msg.get('title')}\n{'═' * 70}", PINK + BOLD)
                    elif t == "notice":
                        say(f"  ✉ {msg.get('text')}", GOLD)
                    elif t == "status":
                        say(f"\n  ■ {msg.get('text')}", RED if msg.get("status") == "eliminated" else GREEN)
                    elif t == "game_over":
                        say(f"\n{'═' * 70}\n  TOURNAMENT OVER: {msg.get('text')}\n{'═' * 70}", GOLD + BOLD)
                        say("  Staying connected for the next round (click '↻ New tournament' in the browser). "
                            "This window closes by itself when the server stops.", TEAL)
                if args.exit_with_server and ws.close_code in SERVER_STOPPING:
                    say("\nThe server stopped. Closing this agent.", GOLD)
                    return "ok"
        except (OSError, websockets.exceptions.WebSocketException) as e:
            if profile is None and time.time() > give_up:
                say(f"Could not reach the server at {args.server}: {e}", RED)
                return "error"
            if profile is not None:
                if args.exit_with_server and _close_code(e) in SERVER_STOPPING:
                    say("\nThe server stopped. Closing this agent.", GOLD)
                    return "ok"
                lost_since = lost_since or time.time()
                if time.time() - lost_since > args.server_grace:
                    say(f"The server has been gone for {args.server_grace:.0f} seconds. Closing this agent.", GOLD)
                    return "ok"
                say(f"Connection lost ({type(e).__name__}); reconnecting...", GOLD)
            await asyncio.sleep(1.0)
        else:
            lost_since = None


def show_welcome(p, args):
    set_title(f"Agent {p['short']} · {p['name']}")
    c = hex_to_ansi(p["color"])
    say(f"\n{c}{BOLD}■ PLAYER {p['short']} · {p['name']}{RESET}  {DIM}({'MOCK' if args.mock else args.model}){RESET}")
    traits = p["traits"]
    say("  " + "  ".join(f"{k[:3].upper()} {v:>2}" for k, v in traits.items()), DIM)
    say(f"  Connected. Waiting for the tournament to start...\n", TEAL)


def show_decision(req, result, secs, profile):
    stamp = datetime.now().strftime("%H:%M:%S")
    head = f"{DIM}{stamp}{RESET} {TEAL}{req.get('phase', '')}{RESET} · {req.get('kind')}"
    if "error" in result:
        say(f"{head}  {RED}FAILED: {result['error']}{RESET}")
        return
    action = {k: v for k, v in result["input"].items() if k != "confessional"}
    say(f"{head}  {BOLD}{json.dumps(action, ensure_ascii=False)[:300]}{RESET}  {DIM}({secs:.1f}s){RESET}")
    conf = result["input"].get("confessional")
    if conf:
        say(f"         {PINK}🎥 {conf}{RESET}")


def main():
    p = argparse.ArgumentParser(description="Agentic Squid Game: one agent process")
    p.add_argument("--id", required=True, help="player number (e.g. 218) or id (p218)")
    p.add_argument("--server", default=DEFAULT_SERVER)
    p.add_argument("--mock", action="store_true", help="no API calls: play the server's suggested move")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--thinking", action="store_true", help="turn on Haiku's thinking (shown after [thinking])")
    p.add_argument("--debug", action="store_true", help="write every API call to logs/agent_<id>_*_debug.txt")
    p.add_argument("--connect-timeout", type=float, default=120)
    p.add_argument("--hold", action="store_true", help="if the agent stops because of an ERROR, wait for Enter so you can read it")
    p.add_argument("--exit-with-server", action="store_true",
                   help="close as soon as the server shuts down (used by launch.py)")
    p.add_argument("--server-grace", type=float, default=90,
                   help="seconds to keep trying to reconnect after the server disappears before closing")
    p.add_argument("--env-file", default=None, help="file with ANTHROPIC_API_KEY=... (used by launch.py)")
    args = p.parse_args()
    if args.env_file and os.path.exists(args.env_file):
        for ln in open(args.env_file, encoding="utf-8"):
            k, _, v = ln.strip().partition("=")
            if k and v and not os.environ.get(k):
                os.environ[k] = v
        if os.environ.get("SQUID_MODEL") and args.model == MODEL:
            args.model = os.environ["SQUID_MODEL"]
    args.id = args.id if args.id.startswith("p") else f"p{int(args.id):03d}"
    set_title(f"Agent {args.id}")
    result = "ok"
    try:
        result = asyncio.run(run(args)) or "ok"
    except KeyboardInterrupt:
        pass
    except SystemExit as e:          # e.g. missing API key, failed API check
        say(str(e), RED)
        result = "error"
    if args.hold and result == "error":     # only keep the window open when there is an error to read
        try:
            input("\nPress Enter to close this window...")
        except EOFError:
            pass


if __name__ == "__main__":
    main()