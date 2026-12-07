# Agentic Squid Game: tournament server

A game server that runs a full tournament between Claude Haiku agents. Each agent runs as its own process, in its own terminal, and connects to the server over a WebSocket. You watch everything live in the browser.

```
Red Light, Green Light → Homeroom 1 → Tug of War → Homeroom 2 → The Tower → Results
```

The **same agents** play every phase. They're built once from the frozen roster and never regenerated, and their **personalities never change**. Whatever they did in one phase follows them into the next.

## Quick start (Windows)

1. Double-click **`setup_env.bat`** (one time). It creates a `.venv` with Python 3.13 and installs the requirements.
2. In a terminal in this folder:

```bat
set ANTHROPIC_API_KEY=sk-ant-...
run.bat launch.py --roster agents.json --tournament spartan
```

This:
- starts the server in this window
- opens **one terminal per agent**, each showing its decisions and confessionals live
- opens the spectator UI at http://127.0.0.1:8765

**Free test run** (no API calls; agents play the server's suggested moves): `run.bat launch.py --tournament test --mock`

**Mac/Linux:** `./setup_env.sh`, then `source .venv/bin/activate`, `export ANTHROPIC_API_KEY=...` and `python launch.py --roster agents.json --tournament spartan`.

## How it fits together

| Part | What it does |
|---|---|
| `server/` | Owns the game. Holds all state and memory, applies the rules, decides what each agent may see, writes the records. Listens on **localhost only**. |
| `agent/` | One process per agent: connects, receives a decision request (system prompt + situation + exactly one tool), asks **Claude Haiku** (`claude-haiku-5-5`), sends the tool input back. |
| `web/` | Spectator UI (HTML/CSS/JS, no build step). Draws what the server streams. |
| `launch.py` | Starts the server, opens the agent terminals and the browser. |

**Protocol** (JSON over WebSocket):
- **Agent → server:** `hello`, then `response {req_id, input}`.
- **Server → agent:** `welcome {profile}`, `request {req_id, phase, kind, system, prompt, tool, deadline_s}`, `phase`, `status`, `game_over`.

If an agent misses its deadline (default 90 s, `--deadline`), the server uses a safe default move and shows a red line in the feed. Agents can crash and reconnect: their memory lives on the server.

## Personalities (bookkeeping)

- **9 traits, 0–10:** kindness, foresight, confidence, leadership, trust (personality); friendly, sarcasm, openness, pedantic (communication). Each value becomes a low (0–3), **medium (4–6)** or high (7–10) behaviour line in `server/traits.py`. Games and homerooms use the same text.
- **Frozen roster:** the first time a tournament starts, `agents.json` is frozen into `tournaments/<name>/roster.json` with a SHA-256 hash. The server checks the hash before every phase and refuses to continue if it changed.
- **Personality vs memory:** personality never changes. Memory (private notes, homeroom marks, mingle conversations, groups) changes as the tournament goes on, and is saved in `tournaments/<name>/state.json`.

## Tournament rules in brief

| Phase | Highlights | Carries forward |
|---|---|---|
| Red Light, Green Light | silent; 0–3 steps; bump players within 1 cell (+1 springboard, victim −2); finish slots = number of players (`--slots` to change) | grudges from bumps |
| Homeroom 1 | the homeroom team's code: Lounge/Kitchen map, spawn declarations, mingle chats, alliances, groups, private marks | **groups decide Tug of War teams**; marks and mingle memories |
| Tug of War | hidden strength commits, secret captain bribes; captain = highest Leadership on each side | bribes revealed |
| Homeroom 2 | same as Homeroom 1; earlier groups persist (minus eliminated members) | groups, memories |
| The Tower | statements, secret DMs, votes; **everyone eliminated earlier is the jury**, which picks the winner | winner |

There is no reviving. If fewer than 2 players are left before a phase, the tournament ends cleanly and saves its records.

**Post-phase reveal:** after each phase, a turn-by-turn record is appended to `history.txt`, including secret actions (commits, team chat, bribes, DMs, private chats, votes). Every agent reads it in later phases, and agents are told about this in advance. `--hide-secrets` turns it off.

## Files per tournament (`tournaments/<name>/`)

- **`roster.json`:** frozen agents and their hash
- **`state.json`:** checkpoint after each phase (used by `--resume`).
- **`history.txt` and `matches/NN_<phase>.txt`:** the turn-by-turn records agents read
- **`events.jsonl`:** every feed event, for analysis or replay

## New rounds, resuming and replays

| You want to… | Do this |
|---|---|
| **Play a new round** | Just run `launch.py` again. **Every launch starts a fresh round** in a new folder: `spartan`, then `spartan-2`, `spartan-3`, … Old rounds are never touched. |
| **Play another round without restarting** | When a tournament ends, click **↻ New tournament** under the board. The same agents (still connected in their terminals) play a fresh tournament with their **starting** personalities and no memory of the last one. |
| **Continue after a crash** | `run.bat launch.py --resume`: continues the newest *unfinished* round of `--tournament` from its last completed phase. |
| **Watch a saved tournament** | `run.bat launch.py --replay` (newest round) or `--replay spartan-2` (that exact round). Read-only: no agents, no API key, nothing is written. Use ▶ Replay under the board. |

The server has the same choices as `--mode new | resume | replay | replay-latest`.

**Stopping:** press **Ctrl+C** in the launcher window, or just close it. The agent windows close by themselves:
- **On Ctrl+C,** the server tells the agents to shut down and they close immediately.
- **If the server window is closed or the server crashes,** the agents notice it's gone and close after 10 seconds (in case it's only restarting).
- **The launcher** also stops every agent process it started.

An agent window only stays open ("Press Enter to close") if that agent stopped because of an **error** you need to read, such as a missing API key. (Agents started by hand, without the launcher, keep trying to reconnect for 90 seconds; see `--server-grace` and `--exit-with-server`.)

## Tug of War teams and alliances

- **Teams keep allies together.** Of all even splits, the server picks the one that keeps the most allies on the same side: homeroom groups count most, then private "ally" marks, and "enemy" marks push players apart.
- **When an alliance has to be split** (e.g. a group of 3 in a 4-player match), the announcement lists it. Each agent is told plainly which allies are on its team and which are now on the **enemy** team, and that those former allies are opponents for the match: if their team wins, it is eliminated. The only rule-based deal across the rope is a captain's bribe.

## Useful options

| Where | Option | What it does |
|---|---|---|
| launch.py | `--mock` | free test run |
| launch.py | `--debug` | agents write full API transcripts to `logs/` |
| launch.py | `--thinking` | turn on Haiku's thinking (shown after `[thinking]`) |
| launch.py | `--model ID` | use another model |
| launch.py | `--no-terminals` | agents run in the background, logs in `logs/agent_*.log` |
| launch.py | `--no-browser` | don't open the browser |
| server (passed through by launch.py) | `--speed 2` | UI pacing; 2 = twice as fast |
| server | `--homeroom-rounds 5` | rounds per homeroom |
| server | `--deadline 90` | seconds an agent has to answer |
| server | `--slots N` | RLGL finish slots |
| server | `--hide-secrets` | records leave out secret actions |
| server | `--history-chars 24000` | how much of the record agents read |
| server | `--seed N` | reproducible randomness |

You can also run the pieces by hand: `python -m server --roster agents.json --tournament x`, then in other terminals `python -m agent --id 218`.

**UI keys:** **R** confessionals · **P** private channels (team chat, bribes, DMs, mingles) · **T** personality table.

## Homeroom code (from the homeroom team)

`server/homeroom/` holds the homeroom team's files: `map_grid.py`, `movement.py`, `turn_log.py`, `personality.py` and `social_tools.py`. Their rules are unchanged. See `server/homeroom/CHANGES.md` for exactly what was changed and why (the async conversion, shared trait text). `server/games/homeroom.py` is the adapter that runs their code inside the tournament.

## Troubleshooting

- **Red "Agent problem" lines:** the agent's own terminal shows the reason (API error, refusal, timeout). Add `--debug` for full transcripts.
- **An agent window shows "API check failed":** check `ANTHROPIC_API_KEY`, your Console credits and the model name.
- **"roster.json was modified":** personalities can't change mid-tournament. Restore the file or use a new `--tournament` name.
- **Port in use:** `--port 8770`.