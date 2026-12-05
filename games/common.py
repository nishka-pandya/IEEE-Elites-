"""Shared pieces for the Agentic Squid Game: Haiku agents, event log, and the 2D viewer.

Each game script (red_light_green_light.py, tug_of_war.py, final_vote.py) imports this module
and runs on its own.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import random
import threading
import time
from datetime import datetime

MODEL = os.environ.get("SQUID_MODEL", "claude-haiku-5-5")

# ---------------------------------------------------------------- look & feel
BG = (14, 14, 20)
GRID = (28, 28, 40)
PANEL = (22, 22, 32)
PANEL_EDGE = (50, 50, 70)
TEXT = (225, 225, 235)
DIM = (120, 120, 140)
PINK = (237, 27, 118)      # guards
TEAL = (36, 159, 156)      # tracksuits
GREEN = (60, 220, 120)
RED = (235, 60, 60)
GOLD = (245, 200, 70)

PLAYER_COLORS = [
    (36, 159, 156), (237, 27, 118), (245, 200, 70), (120, 170, 255),
    (180, 120, 255), (255, 140, 70), (90, 220, 120), (240, 240, 240),
    (255, 100, 150), (100, 220, 220), (200, 200, 90), (160, 110, 80),
]
PLAYER_NUMBERS = [1, 67, 101, 199, 218, 240, 456, 212, 69, 120, 333, 388]
# ---------------------------------------------------------------- personality traits (0-10)
# Each trait maps to a behaviour instruction for low (0-3), medium (4-6) and high (7-10) values.
TRAITS = {
    # personality traits
    "kindness": (
        "You show rivals no mercy. If setting someone back helps you even slightly, you do it.",
        "You help others when it costs you little, but your own survival comes first.",
        "You dislike setting other players back. You avoid it unless your own place in the game depends on it, and you help others when you can.",
    ),
    "foresight": (
        "You live in the moment: you decide based on what is right in front of you and rarely plan beyond this turn.",
        "You think a turn or two ahead.",
        "You plan many turns ahead: you track odds, resources and what others are likely to do, and you sacrifice short-term gains for the long game.",
    ),
    "confidence": (
        "You doubt yourself. You play it safe, wait for others to act first, and avoid big risks.",
        "You take measured, calculated risks.",
        "You trust your instincts completely and take bold, aggressive risks.",
    ),
    "leadership": (
        "You prefer to follow. You go along with others' plans and avoid taking charge.",
        "You lead when needed but are happy to follow a good plan.",
        "You are a natural leader. You take charge, propose the plan and push others to follow it.",
    ),
    "trust": (
        "You trust no one. Assume others are bluffing, verify everything and expect alliances to be broken.",
        "You give people a chance but watch for signs they will break a deal.",
        "You take people at their word, believe promises and honour your own deals.",
    ),
    # communication traits (how you talk)
    "friendly": (
        "When you talk, you are cold, curt and unfriendly.",
        "When you talk, you are polite but businesslike.",
        "When you talk, you are warm, encouraging and personable.",
    ),
    "sarcasm": (
        "You speak earnestly and literally, never sarcastic.",
        "You use the occasional dry, sarcastic remark.",
        "You are heavily sarcastic: you mock, tease and needle people constantly.",
    ),
    "openness": (
        "You are secretive. You reveal as little as possible about your plans, intentions and what you know.",
        "You share some of your thinking but keep key plans to yourself.",
        "You are an open book. You share your plans, reasoning and information freely.",
    ),
}
TRAIT_NAMES = list(TRAITS)
TRAIT_ABBR = {"kindness": "KIN", "foresight": "FOR", "confidence": "CON", "leadership": "LEA",
              "trust": "TRU", "friendly": "FRI", "sarcasm": "SAR", "openness": "OPE"}


def describe_traits(traits: dict) -> str:
    lines = []
    for t in TRAIT_NAMES:
        v = traits[t]
        level = 0 if v <= 3 else (1 if v <= 6 else 2)
        lines.append(f"- {t.capitalize()} {v}/10: {TRAITS[t][level]}")
    return "\n".join(lines)


def load_agent_specs(path: str | None) -> list[dict]:
    """Read agent personalities from a JSON file. Accepts a list or {"agents": [...]}.

    Each entry: {"name": "...", "number": 456, "traits": {"kindness": 0-10, ...}}
    (traits may also be given at the top level of the entry). Missing traits default to 5.
    """
    if not path:
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("agents", data) if isinstance(data, dict) else data
    specs = []
    for i, e in enumerate(entries):
        raw = {k.lower(): v for k, v in {**e, **e.get("traits", {})}.items()}
        unknown = [k for k in raw if k not in TRAITS and k not in ("name", "number", "traits", "color", "team")]
        if unknown:
            raise SystemExit(f"{path}: agent #{i + 1} has unknown field(s) {unknown}. Traits are: {', '.join(TRAIT_NAMES)}")
        traits = {}
        for t in TRAIT_NAMES:
            try:
                v = int(raw.get(t, 5))
            except (TypeError, ValueError):
                raise SystemExit(f"{path}: agent #{i + 1} trait '{t}' must be a number 0-10")
            if not 0 <= v <= 10:
                raise SystemExit(f"{path}: agent #{i + 1} trait '{t}' = {v}; must be 0-10")
            traits[t] = v
        team = raw.get("team")
        if team is not None and str(team).strip().lower() not in TEAM_ALIASES:
            raise SystemExit(f"{path}: agent #{i + 1} team '{team}' must be one of: triangle, circle (or 1, 2)")
        specs.append({"name": raw.get("name"), "number": raw.get("number"), "traits": traits,
                      "team": TEAM_ALIASES[str(team).strip().lower()] if team is not None else None})
    return specs


# Tug of War sides: "team" in the agents file -> 0 (TRIANGLE) or 1 (CIRCLE)
TEAM_ALIASES = {"triangle": 0, "1": 0, "a": 0, "circle": 1, "2": 1, "b": 1}


def random_traits(rng: random.Random) -> dict:
    return {t: rng.randint(0, 10) for t in TRAIT_NAMES}


BASE_SYSTEM = (
    "You are {name}, a player in a turn-based strategy game show played between AI agents. "
    "Players who are eliminated leave the game; the last player remaining wins the prize. "
    "Your goal is to stay in the game and win. Doing nothing is not safe: in most rounds, stalling also gets you eliminated.\n\n"
    "YOUR PERSONALITY (stay true to it; it should visibly shape every decision and message):\n{personality}\n\n"
    "Like in any strategy board game, you may bluff and make or break alliances, as far as your personality allows. "
    "Keep any message you write to other players under 35 words. "
    "Always respond by calling the provided tool. In the `confessional` field, say one or two short in-character "
    "lines to the show's confession camera about your move, the way a reality-TV contestant would. "
    "Other players never see the confessional."
)


class Agent:
    def __init__(self, idx: int, mock: bool = False, client=None, model: str = MODEL,
                 traits: dict | None = None, name: str | None = None, number: int | None = None):
        self.idx = idx
        self.number = int(number) if number is not None else PLAYER_NUMBERS[idx % len(PLAYER_NUMBERS)]
        self.short = f"{self.number:03d}"
        self.name = f"Player {self.short}" + (f" ({name})" if name else "")
        self.nickname = name or ""
        self.team = None                 # optional Tug of War side from the agents file (0/1)
        self.color = PLAYER_COLORS[idx % len(PLAYER_COLORS)]
        self.traits = traits or {t: 5 for t in TRAIT_NAMES}
        self.personality = describe_traits(self.traits)
        self.mock = mock
        self.client = client
        self.model = model
        self.alive = True
        self.notes: list[str] = []      # private memory (DMs received, secret offers...)
        self.last_reasoning = ""

    def system(self, rules: str) -> str:
        text = BASE_SYSTEM.format(name=self.name, personality=self.personality)
        if HISTORY["text"]:
            text += ("\n\nRECORD OF PREVIOUS MATCHES THIS SEASON (every player has read it; players are identified "
                     "by number and may appear again). It shows, turn by turn, what each player actually did. Use it to "
                     "decide whom to trust, team up with, avoid or target, to spot who keeps their word and who doesn't, "
                     "and let it colour how you talk to each player:\n" + HISTORY["text"])
        text += "\n\nGAME RULES:\n" + rules
        if Agent.reveal_after:
            text += ("\n- POST-MATCH REVEAL: when this match ends, a turn-by-turn record of everyone's actions, INCLUDING "
                     "secret ones (individual choices, team chat, bribes, DMs and who voted for whom), is published to all "
                     "players and read before future matches. Your reputation follows you.")
        return text

    @property
    def label(self) -> str:
        """Compact id for records: '218 The Strategist'."""
        return self.short + (f" {self.nickname}" if self.nickname else "")

    def act(self, rules: str, prompt: str, tool: str, schema: dict, default: dict, mock_fn=None) -> dict:
        """Ask the agent for one action. Returns the tool input dict (falls back to `default`)."""
        if self.mock:
            time.sleep(random.uniform(0.05, 0.25))
            out = mock_fn() if mock_fn else dict(default)
            out.setdefault("reasoning", "(mock agent)")
            self.last_reasoning = out["reasoning"]
            return out
        schema = dict(schema)
        props = dict(schema.get("properties", {}))
        # A short in-character comment for spectators. (Not a request for the model's internal reasoning:
        # asking for that trips the API's reasoning_extraction filter. Use --thinking to see real thinking.)
        props.setdefault(CONFESSIONAL, {"type": "string",
                                        "description": "One or two short in-character lines to the confession camera about this move."})
        schema["properties"] = props
        schema["required"] = list(dict.fromkeys(schema.get("required", []) + [CONFESSIONAL]))
        if self.notes:
            prompt += "\n\nYOUR PRIVATE NOTES (only you know these):\n" + "\n".join(self.notes[-12:])
        last_err = None
        for attempt in range(3):
            kwargs = dict(
                model=self.model,
                max_tokens=self.max_tokens(),
                # cache the long, stable system prompt (personality + season history + rules): much cheaper
                system=[{"type": "text", "text": self.system(rules), "cache_control": {"type": "ephemeral"}}],
                tools=[{"name": tool, "description": "Submit your action for this phase.", "input_schema": schema}],
                tool_choice={"type": "tool", "name": tool},
                messages=[{"role": "user", "content": prompt}],
            )
            if not Agent.thinking:
                # Haiku 5.5 thinks by default, and thinking eats into max_tokens, so turn it off unless
                # --thinking is used: faster, cheaper, and the tool call can't get cut off.
                kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
            else:
                # Official thinking mode: the API returns (summarized) thinking blocks we can show.
                kwargs["extra_body"] = {"thinking": {"type": "adaptive", "display": "summarized"}}
            t0 = time.time()
            try:
                resp = self.client.messages.create(**kwargs)
            except Exception as e:
                debug_call(self, tool, attempt, kwargs, None, time.time() - t0, error=e)
                msg = str(e)
                if not Agent.thinking and "thinking" in msg.lower() and ("disabled" in msg.lower() or "400" in msg):
                    # this model refuses thinking=disabled: switch to thinking mode with a bigger budget
                    Agent.thinking = True
                    report_error(self, "model does not allow disabling thinking; switching to thinking mode")
                    continue
                last_err = f"{type(e).__name__}: {msg[:200]}"
                report_error(self, last_err)
                time.sleep(2 + 2 * attempt)
                continue
            debug_call(self, tool, attempt, kwargs, resp, time.time() - t0)
            if resp.stop_reason == "refusal":
                # The API's safety classifier blocked this request; the tool input is empty, not a real choice.
                d = stop_details(resp)
                last_err = f"REFUSED by API safety filter (category={d.get('category')}): {d.get('explanation') or ''}".strip()
                report_error(self, last_err)
                if d.get("category") == "reasoning_extraction":
                    break   # changing models won't help: the request itself must change
                if Agent.fallback_model and kwargs["model"] != Agent.fallback_model:
                    self.model = Agent.fallback_model
                    report_error(self, f"retrying with fallback model {Agent.fallback_model}")
                continue
            got = next((b for b in resp.content if b.type == "tool_use"), None)
            missing = [k for k in schema["required"] if got is None or k not in got.input]
            if got is not None and not missing:
                out = dict(got.input)
                # the games read `reasoning`; fill it with the confessional (+ real thinking, if --thinking)
                text = str(out.pop(CONFESSIONAL, "")).strip()
                thought = " ".join(getattr(b, "thinking", "") or "" for b in resp.content if b.type == "thinking").strip()
                if thought:
                    text = (f"\"{text}\"  " if text else "") + f"[thinking] {thought}"
                out["reasoning"] = text
                self.last_reasoning = text
                return out
            last_err = f"no usable action (stop_reason={resp.stop_reason}, missing {missing})"
            report_error(self, last_err)
        out = dict(default)
        out["reasoning"] = f"(API FAILED, used default action: {last_err})"
        self.last_reasoning = out["reasoning"]
        return out

    @staticmethod
    def max_tokens() -> int:
        return 6000 if Agent.thinking else 1024


CONFESSIONAL = "confessional"
Agent.thinking = False        # set by --thinking
Agent.fallback_model = None   # set by --fallback-model
Agent.reveal_after = True     # --hide-secrets turns this off


def stop_details(resp) -> dict:
    """The refusal's category/explanation (works whether or not the SDK version knows the field)."""
    d = getattr(resp, "stop_details", None)
    if d is None:
        d = (getattr(resp, "model_extra", None) or {}).get("stop_details")
    if d is None:
        return {}
    if isinstance(d, dict):
        return d
    return {k: getattr(d, k, None) for k in ("type", "category", "explanation")}


DEBUG = {"on": False, "path": None, "lock": threading.Lock(), "n": 0}


def enable_debug(game: str, log_dir: str = "logs"):
    os.makedirs(log_dir, exist_ok=True)
    DEBUG["on"] = True
    DEBUG["path"] = os.path.join(log_dir, f"{game}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_debug.txt")
    print(f"[debug] full agent transcripts -> {DEBUG['path']}")


def debug_call(agent, tool, attempt, kwargs, resp, secs, error=None):
    """Write one complete API exchange to the debug file, and a one-line summary to the terminal."""
    if not DEBUG["on"]:
        return
    import sys
    with DEBUG["lock"]:
        DEBUG["n"] += 1
        n = DEBUG["n"]
        lines = ["=" * 100,
                 f"CALL #{n}  {datetime.now().strftime('%H:%M:%S')}  {agent.name}  tool={tool}  attempt={attempt + 1}  "
                 f"model={kwargs['model']}  max_tokens={kwargs['max_tokens']}  "
                 f"thinking={'disabled' if 'extra_body' in kwargs else 'on'}  ({secs:.1f}s)",
                 "-" * 40 + " SYSTEM PROMPT",
                 kwargs["system"] if isinstance(kwargs["system"], str) else "\n".join(b["text"] for b in kwargs["system"]),
                 "-" * 40 + " USER PROMPT (this turn)", kwargs["messages"][0]["content"],
                 "-" * 40 + " TOOL SCHEMA", json.dumps(kwargs["tools"][0]["input_schema"], indent=1)]
        if error is not None:
            lines += ["-" * 40 + " ERROR", f"{type(error).__name__}: {error}"]
            summary = f"ERROR {type(error).__name__}: {str(error)[:150]}"
        else:
            u = getattr(resp, "usage", None)
            usage = f"in={getattr(u, 'input_tokens', '?')} out={getattr(u, 'output_tokens', '?')}" if u else ""
            lines.append("-" * 40 + f" RAW RESPONSE  stop_reason={resp.stop_reason}  {usage}")
            if resp.stop_reason == "refusal":
                lines.append(f"STOP DETAILS: {json.dumps(stop_details(resp), default=str)}")
            got = None
            for b in resp.content:
                if b.type == "tool_use":
                    got = b.input
                    lines.append(f"[tool_use {b.name}]\n" + json.dumps(b.input, indent=1, ensure_ascii=False))
                elif b.type == "text":
                    lines.append(f"[text]\n{b.text}")
                elif b.type == "thinking":
                    lines.append(f"[thinking]\n{getattr(b, 'thinking', '')}")
                else:
                    lines.append(f"[{b.type}]")
            if resp.stop_reason == "refusal":
                summary = f"REFUSED BY API SAFETY FILTER {json.dumps(stop_details(resp), default=str)}"
            elif got is not None:
                action = {k: v for k, v in got.items() if k != CONFESSIONAL}
                summary = f"{json.dumps(action)}  (stop={resp.stop_reason}, {secs:.1f}s)\n        says: {got.get(CONFESSIONAL, '')}"
            else:
                summary = f"NO ACTION (stop={resp.stop_reason})"
        with open(DEBUG["path"], "a", encoding="utf-8") as f:
            f.write("\n".join(str(x) for x in lines) + "\n\n")
        print(f"[debug #{n}] {agent.short} {tool}: {summary}", file=sys.stderr, flush=True)


def report_error(agent, msg: str):
    """API problems are printed to the console and shown in red in the feed (never silent)."""
    import sys
    print(f"[API] {agent.name}: {msg}", file=sys.stderr, flush=True)
    if ERROR_SINK is not None:
        ERROR_SINK(agent, msg)


ERROR_SINK = None


def check_api(client, model: str):
    """One tiny call before the game starts, so a bad key/model/credit problem fails loudly up front."""
    kwargs = dict(model=model, max_tokens=Agent.max_tokens(), messages=[{"role": "user", "content": "Reply with OK."}])
    if not Agent.thinking:
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
    try:
        client.messages.create(**kwargs)
    except Exception as e:
        msg = str(e)
        if not Agent.thinking and "thinking" in msg.lower():
            Agent.thinking = True
            print("Note: this model doesn't allow disabling thinking; using thinking mode.")
            return check_api(client, model)
        raise SystemExit(f"API check failed for model '{model}':\n  {type(e).__name__}: {msg}\n"
                         "Check your ANTHROPIC_API_KEY, that your Console account has credits, and the model name (--model).")
    print(f"API OK ({model}, thinking {'on' if Agent.thinking else 'off'}).")


# ---------------------------------------------------------------- season records (match summaries)
RECORDS_DIR = "records"
HISTORY_CHARS = 24000         # most recent part of the season history that agents read (--history-chars)
HISTORY = {"text": "", "path": None, "dir": None}


def load_history(args):
    """Load records/<season>/history.txt so agents can read what happened in earlier matches."""
    d = os.path.join(RECORDS_DIR, args.season)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "history.txt")
    if args.fresh and os.path.exists(path):
        old = os.path.join(d, f"history_archived_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        os.rename(path, old)
        print(f"Started a fresh season history (old one saved as {old}).")
    HISTORY["path"], HISTORY["dir"] = path, d
    limit = getattr(args, "history_chars", None) or HISTORY_CHARS
    Agent.reveal_after = not getattr(args, "hide_secrets", False)
    text = ""
    if not args.no_history and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        if len(text) > limit:   # keep the newest matches, cut at a match boundary
            tail = text[-limit:]
            cut = tail.find("=== MATCH")
            text = "(older matches omitted)\n" + (tail[cut:] if cut >= 0 else tail)
    HISTORY["text"] = text
    if text:
        n = text.count("=== MATCH")
        print(f"Agents will read {n} previous match summar{'y' if n == 1 else 'ies'} from {path}.")


def save_match_summary(state, args, title: str, lines: list[str]) -> str | None:
    """Write a compact public summary of this match and append it to the season history."""
    if args.no_record or HISTORY["path"] is None:
        return None
    prev = ""
    if os.path.exists(HISTORY["path"]):
        with open(HISTORY["path"], encoding="utf-8") as f:
            prev = f.read()
    n = prev.count("=== MATCH") + 1
    head = f"=== MATCH {n}: {title} · {datetime.now().strftime('%Y-%m-%d %H:%M')} ==="
    text = head + "\n" + "\n".join(lines).rstrip() + "\n"
    match_path = os.path.join(HISTORY["dir"], f"match_{n:02d}_{state.game}.txt")
    with open(match_path, "w", encoding="utf-8") as f:
        f.write(text)
    with open(HISTORY["path"], "a", encoding="utf-8") as f:
        f.write(("\n" if prev and not prev.endswith("\n\n") else "") + text + "\n")
    state.event("system", f"Match summary saved: {match_path}")
    if HISTORY_ECHO:
        print("\n" + text)
    return match_path


HISTORY_ECHO = True


def make_agents(n: int, args) -> list[Agent]:
    """Create n agents. Personalities come from --agents FILE (in order); extra agents get random traits."""
    load_history(args)
    client = None
    if not args.mock:
        import anthropic
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise SystemExit("Set ANTHROPIC_API_KEY (or run with --mock).")
        client = anthropic.Anthropic(max_retries=4)
        if getattr(args, "debug", False):
            import sys
            enable_debug(os.path.splitext(os.path.basename(sys.argv[0]))[0] or "game")
        Agent.thinking = bool(getattr(args, "thinking", False))
        Agent.fallback_model = getattr(args, "fallback_model", None)
        check_api(client, args.model)
    rng = random.Random(args.seed)
    specs = load_agent_specs(args.agents)
    if args.agents and len(specs) < n:
        print(f"Note: {args.agents} defines {len(specs)} agents; {n - len(specs)} more get random traits.")
    order = list(range(len(PLAYER_NUMBERS)))
    rng.shuffle(order)
    used = {s["number"] for s in specs if s.get("number") is not None}
    free_numbers = [PLAYER_NUMBERS[i] for i in order if PLAYER_NUMBERS[i] not in used]
    agents = []
    for i in range(n):
        spec = specs[i] if i < len(specs) else {"traits": random_traits(rng)}
        number = spec.get("number")
        if number is None:
            number = free_numbers.pop(0) if free_numbers else 500 + i
        agents.append(Agent(i, mock=args.mock, client=client, model=args.model,
                            traits=spec["traits"], name=spec.get("name"), number=number))
        agents[-1].team = spec.get("team")
    if len({a.number for a in agents}) != len(agents):
        raise SystemExit("Two agents share the same player number; fix 'number' in your agents file.")
    return agents


def player_count(args, default: int) -> int:
    """--players if given, else the number of agents in --agents, else the game default."""
    if args.players:
        return args.players
    if args.agents:
        return len(load_agent_specs(args.agents)) or default
    return default


def traits_line(a) -> str:
    return " ".join(f"{TRAIT_ABBR[t]}{a.traits[t]}" for t in TRAIT_NAMES)


def announce_agents(state, agents):
    for a in agents:
        state.event("system", f"{a.name}: {traits_line(a)}", color=a.color, private=True)


def parallel(agents, fn):
    """Run fn(agent) for every agent at once (simultaneous secret moves). Returns {agent: result}."""
    agents = list(agents)
    if not agents:
        return {}
    with cf.ThreadPoolExecutor(max_workers=min(12, len(agents))) as ex:
        futures = {a: ex.submit(fn, a) for a in agents}
        return {a: f.result() for a, f in futures.items()}


def clamp_int(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- shared state + log
class GameState:
    """Thread-safe-ish state shared between the game thread and the renderer."""

    def __init__(self, game: str, log_dir: str = "logs"):
        self.lock = threading.RLock()
        self.game = game
        self.feed: list[dict] = []          # what the sidebar shows
        self.banner = ""
        self.sub_banner = ""
        self.over = False
        self.paused = False
        self.pot = 0
        self.agents: list = []              # for the trait overlay (T)
        os.makedirs(log_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = os.path.join(log_dir, f"{game}_{stamp}.jsonl")
        self._log = open(self.log_path, "a", encoding="utf-8")

    def event(self, kind: str, text: str, who=None, private: bool = False, channel: str = "public", color=None, **data):
        """kind: system | chat | reason. private=True means players can't see it (spectator only)."""
        e = {
            "t": round(time.time(), 2), "kind": kind, "text": text, "channel": channel,
            "who": who.short if who is not None else None, "private": private, **data,
        }
        with self.lock:
            self.feed.append({**e, "color": color or (who.color if who is not None else None)})
            self._log.write(json.dumps(e) + "\n")
            self._log.flush()
        if HEADLESS:
            tag = f"[{channel}]" if channel != "public" else ""
            name = f"{who.name}" if who is not None else "★"
            pre = "   (confessional) " if kind == "reason" else ""
            print(f"{pre}{name}{tag}: {text}" if who is not None else f"★ {text}")

    def set_banner(self, banner: str, sub: str = ""):
        with self.lock:
            self.banner, self.sub_banner = banner, sub

    def wait(self, seconds: float):
        """Sleep that respects pause (SPACE)."""
        end = time.time() + seconds
        while time.time() < end or self.paused:
            time.sleep(0.05)
            if self.paused:
                end = max(end, time.time() + 0.05)


HEADLESS = False


def base_args(description: str, default_players: int) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--players", type=int, default=None,
                   help=f"number of agents (default: number in --agents file, else {default_players})")
    p.add_argument("--agents", default=None, metavar="FILE",
                   help="JSON file with each agent's personality traits (see agents.json / make_agents.py)")
    p.add_argument("--mock", action="store_true", help="random agents, no API calls (for testing visuals)")
    p.add_argument("--headless", action="store_true", help="no window, print to console")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--speed", type=float, default=1.0, help="animation speed multiplier")
    p.add_argument("--screenshot", default=None, help=argparse.SUPPRESS)  # save last frame & exit (testing)
    p.add_argument("--season", default="season1", metavar="NAME",
                   help="match summaries are saved to records/NAME/ and agents read that season's history (default season1)")
    p.add_argument("--fresh", action="store_true", help="start the season history over (the old file is archived)")
    p.add_argument("--no-history", action="store_true", help="agents do NOT read previous match summaries")
    p.add_argument("--no-record", action="store_true", help="don't save a summary of this match")
    p.add_argument("--hide-secrets", action="store_true",
                   help="match records leave out secret actions (tug commits, team chat, DMs, individual votes); "
                        "by default they are revealed after the match and agents are told so")
    p.add_argument("--history-chars", type=int, default=None,
                   help=f"how much of the season history agents read (default {HISTORY_CHARS} characters, newest first)")
    p.add_argument("--debug", action="store_true",
                   help="record every agent API call in full (prompt, raw reply, stop reason, tokens) to logs/*_debug.txt "
                        "and print a one-line summary of each call")
    p.add_argument("--fallback-model", default=None, metavar="MODEL",
                   help="if a call is refused by the API safety filter, retry that agent with this model (e.g. claude-sonnet-5-5)")
    p.add_argument("--thinking", action="store_true",
                   help="turn on the API's thinking and show its (summarized) thinking in the feed (slower, pricier; default off)")
    p.add_argument("--traits-overlay", action="store_true", help="start with the personality table open (T toggles)")
    return p


# ---------------------------------------------------------------- viewer
W, H = 1280, 760
BOARD_W = 840
SIDEBAR_X = BOARD_W


class Viewer:
    def __init__(self, title: str):
        import pygame
        self.pg = pygame
        pygame.init()
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption(title)
        mono = "consolas,menlo,dejavusansmono,couriernew,monospace"
        self.f_big = pygame.font.SysFont(mono, 30, bold=True)
        self.f_med = pygame.font.SysFont(mono, 18, bold=True)
        self.f_small = pygame.font.SysFont(mono, 14)
        self.f_tiny = pygame.font.SysFont(mono, 12)
        self.show_reasoning = True
        self.show_private = True
        self.show_traits = False
        self.scroll = 0

    def traits_overlay(self, state: GameState):
        pg = self.pg
        agents = state.agents
        if not agents:
            return
        col_w, row_h = 62, 30
        name_w = 250
        w = name_w + col_w * len(TRAIT_NAMES) + 30
        h = 80 + row_h * len(agents)
        x0, y0 = (BOARD_W - w) // 2, max(100, (H - h) // 2)
        surf = pg.Surface((w, h), pg.SRCALPHA)
        surf.fill((10, 10, 16, 250))
        self.screen.blit(surf, (x0, y0))
        pg.draw.rect(self.screen, PINK, (x0, y0, w, h), 2, border_radius=6)
        self.text("PERSONALITIES  (T to close)", (x0 + 14, y0 + 10), self.f_med, PINK)
        for j, t in enumerate(TRAIT_NAMES):
            self.text(TRAIT_ABBR[t], (x0 + name_w + j * col_w + col_w // 2, y0 + 50), self.f_tiny,
                      TEAL if j >= 5 else GOLD, center=True)
        for i, a in enumerate(agents):
            y = y0 + 66 + i * row_h
            pg.draw.rect(self.screen, a.color if a.alive else tuple(c // 3 for c in a.color), (x0 + 14, y + 4, 14, 14), border_radius=3)
            self.text(a.name[:25], (x0 + 36, y + 3), self.f_small, TEXT if a.alive else DIM)
            for j, t in enumerate(TRAIT_NAMES):
                v = a.traits[t]
                cx = x0 + name_w + j * col_w
                pg.draw.rect(self.screen, (40, 40, 55), (cx + 6, y + 8, col_w - 12, 6))
                pg.draw.rect(self.screen, TEAL if j >= 5 else GOLD, (cx + 6, y + 8, int((col_w - 12) * v / 10), 6))
                self.text(str(v), (cx + col_w // 2, y + 16), self.f_tiny, TEXT, center=True)

    # -- primitives
    def text(self, s, pos, font=None, color=TEXT, center=False, right=False):
        font = font or self.f_small
        img = font.render(str(s), True, color)
        r = img.get_rect()
        if center:
            r.center = pos
        elif right:
            r.topright = pos
        else:
            r.topleft = pos
        self.screen.blit(img, r)
        return r

    def grid(self, rect, cell=20):
        x0, y0, w, h = rect
        for x in range(x0, x0 + w + 1, cell):
            self.pg.draw.line(self.screen, GRID, (x, y0), (x, y0 + h))
        for y in range(y0, y0 + h + 1, cell):
            self.pg.draw.line(self.screen, GRID, (x0, y), (x0 + w, y))

    def player_block(self, agent, center, size=26, dead=False, label=True, glow=None):
        pg = self.pg
        x, y = int(center[0]), int(center[1])
        r = pg.Rect(0, 0, size, size)
        r.center = (x, y)
        if glow:
            g = r.inflate(8, 8)
            pg.draw.rect(self.screen, glow, g, 2, border_radius=5)
        col = tuple(c // 4 for c in agent.color) if dead else agent.color
        pg.draw.rect(self.screen, col, r, border_radius=4)
        pg.draw.rect(self.screen, (0, 0, 0), r, 2, border_radius=4)
        if dead:
            pg.draw.line(self.screen, RED, r.topleft, r.bottomright, 3)
            pg.draw.line(self.screen, RED, r.topright, r.bottomleft, 3)
        if label:
            self.text(agent.short, (x, y + size // 2 + 8), self.f_tiny, DIM if dead else TEXT, center=True)

    def wrap(self, s, font, width):
        words, lines, cur = str(s).split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if font.size(t)[0] <= width:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines or [""]

    def sidebar(self, state: GameState):
        pg = self.pg
        pg.draw.rect(self.screen, PANEL, (SIDEBAR_X, 0, W - SIDEBAR_X, H))
        pg.draw.line(self.screen, PANEL_EDGE, (SIDEBAR_X, 0), (SIDEBAR_X, H), 2)
        self.text("LIVE FEED", (SIDEBAR_X + 14, 12), self.f_med, PINK)
        flags = f"[R]confessionals {'ON' if self.show_reasoning else 'off'} [P]private {'ON' if self.show_private else 'off'} [T]traits [SPACE]pause"
        self.text(flags, (SIDEBAR_X + 14, 36), self.f_tiny, DIM)
        width = W - SIDEBAR_X - 28
        with state.lock:
            feed = list(state.feed)
        rows = []
        for e in feed:
            if e["kind"] == "reason" and not self.show_reasoning:
                continue
            if e["channel"] != "public" and e["kind"] != "reason" and not self.show_private:
                continue
            rows.append(e)
        # render bottom-up
        y = H - 10
        idx = len(rows) - 1 - self.scroll
        while idx >= 0 and y > 60:
            e = rows[idx]
            col = e.get("color") or TEXT
            if e["kind"] == "system":
                head, body_col, font = "", GOLD, self.f_small
                body = "★ " + e["text"]
            elif e["kind"] == "reason":
                head, body_col, font = f"{e['who']} confessional:", DIM, self.f_tiny
                body = e["text"]
            else:
                ch = "" if e["channel"] == "public" else f" [{e['channel']}]"
                head, body_col, font = f"{e['who']}{ch}:", TEXT, self.f_small
                body = e["text"]
            lines = self.wrap(body, font, width - 10)
            block_h = len(lines) * (font.get_linesize()) + (16 if head else 0) + 6
            if y - block_h < 58:
                break
            y -= block_h
            yy = y
            if head:
                hc = DIM if e["kind"] == "reason" else col
                if e["channel"] != "public" and e["kind"] == "chat":
                    hc = tuple(min(255, c) for c in col)
                self.text(head, (SIDEBAR_X + 14, yy), self.f_tiny, hc)
                yy += 16
            for ln in lines:
                self.text(ln, (SIDEBAR_X + 22 if e["kind"] == "reason" else SIDEBAR_X + 14, yy), font,
                          body_col if e["kind"] != "reason" else (150, 150, 170))
                yy += font.get_linesize()
            idx -= 1
        pg.draw.rect(self.screen, PANEL, (SIDEBAR_X + 2, 50, W - SIDEBAR_X, 10))

    def header(self, state: GameState, title: str):
        self.text(title, (24, 14), self.f_big, PINK)
        with state.lock:
            banner, sub, pot = state.banner, state.sub_banner, state.pot
        self.text(banner, (24, 54), self.f_med, TEXT)
        if sub:
            self.text(sub, (24, 78), self.f_small, DIM)
        if pot:
            self.text(f"PRIZE POT  ₩{pot:,}", (BOARD_W - 20, 18), self.f_med, GOLD, right=True)
        if state.paused:
            self.text("PAUSED", (BOARD_W // 2, H // 2), self.f_big, GOLD, center=True)

    def loop(self, state: GameState, draw_board, title: str, screenshot: str | None = None):
        pg = self.pg
        clock = pg.time.Clock()
        over_since = None
        while True:
            for ev in pg.event.get():
                if ev.type == pg.QUIT or (ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE):
                    pg.quit()
                    os._exit(0)
                if ev.type == pg.KEYDOWN:
                    if ev.key == pg.K_r:
                        self.show_reasoning = not self.show_reasoning
                    elif ev.key == pg.K_p:
                        self.show_private = not self.show_private
                    elif ev.key == pg.K_SPACE:
                        state.paused = not state.paused
                    elif ev.key == pg.K_t:
                        self.show_traits = not self.show_traits
                if ev.type == pg.MOUSEWHEEL:
                    self.scroll = max(0, self.scroll + ev.y)
            self.screen.fill(BG)
            draw_board(self)
            self.header(state, title)
            if self.show_traits:
                self.traits_overlay(state)
            self.sidebar(state)
            pg.display.flip()
            clock.tick(30)
            if screenshot and state.over:
                over_since = over_since or time.time()
                if time.time() - over_since > 0.5:
                    pg.image.save(self.screen, screenshot)
                    pg.quit()
                    return


def run(state: GameState, game_fn, draw_board, title: str, args):
    """Run game_fn in a background thread while the main thread draws."""
    global HEADLESS, ERROR_SINK
    HEADLESS = args.headless
    ERROR_SINK = lambda a, msg: state.event("system", f"API problem ({a.name}): {msg}", color=RED)

    def wrapped():
        try:
            game_fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            state.event("system", f"ENGINE ERROR: {e}")
        finally:
            state.over = True

    if args.headless:
        wrapped()
        print(f"\nLog written to {state.log_path}")
        return
    t = threading.Thread(target=wrapped, daemon=True)
    viewer = Viewer(title)
    viewer.show_traits = args.traits_overlay
    t.start()
    viewer.loop(state, draw_board, title, screenshot=args.screenshot)
    print(f"Log written to {state.log_path}")


def public_log_text(state: GameState, n: int = 30) -> str:
    """Last n public chat/system lines, formatted for an agent prompt."""
    with state.lock:
        lines = [e for e in state.feed if not e["private"] and e["channel"] == "public"]
    out = []
    for e in lines[-n:]:
        out.append(f"- {e['text']}" if e["who"] is None else f"- Player {e['who']}: {e['text']}")
    return "\n".join(out) if out else "(nothing yet)"
