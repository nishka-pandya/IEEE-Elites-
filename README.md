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
run.bat launch.py
```

This starts the server and opens the spectator UI at http://127.0.0.1:8765 on the **PLAYER SELECT** screen:

1. **Build your cast (2–12 players).** Click **+ Add player**, or **🎲 Generate N random** (N from 2 to 11), or **Example cast** (loads `agents.json`). Click a card to edit it on the right: face (18 cartoon faces), colour, name, player number, and one slider per trait. Each slider shows the exact behaviour line that value gives the agent (low / mid / high). Your draft is remembered by the browser.
2. **Match settings** along the bottom: tournament name, homeroom rounds, speed, secrets, **Brains** (Claude Haiku, or Mock for a free test) and thinking.
3. **START GAME ▶.** The server freezes the roster and starts **one agent process per player** (in its own terminal; `--no-terminals` runs them in the background with logs in `logs/`). They connect and the games begin.

Open the creator again any time with **⚙ Setup**. Starting while a tournament is still running asks first, then stops the old agents.

**Free test run** (no API calls): choose **Mock** under Brains, or start with `run.bat launch.py --mock` so Mock is preselected.

**Skip the creator:** `run.bat launch.py --roster agents.json --tournament spartan` starts straight from a JSON file, as before.

**Mac/Linux:** `./setup_env.sh`, then `source .venv/bin/activate`, `export ANTHROPIC_API_KEY=...` and `python launch.py`.

## How it fits together

| Part | What it does |
|---|---|
| `server/` | Owns the game. Holds all state and memory, applies the rules, decides what each agent may see, writes the records. Listens on **localhost only**. |
| `agent/` | One process per agent: connects, receives a decision request (system prompt + situation + exactly one tool), asks **Claude Haiku** (`claude-haiku-5-5`), sends the tool input back. |
| `web/` | Spectator UI (HTML/CSS/JS, no build step). Draws what the server streams. |
| `server/spawner.py` | Starts (and stops) one agent process per player when a tournament begins. |
| `launch.py` | Starts the server and opens the browser. The server starts the agents. |

**Protocol** (JSON over WebSocket):
- **Agent → server:** `hello`, then `response {req_id, input}`.
- **Server → agent:** `welcome {profile}`, `request {req_id, phase, kind, system, prompt, tool, deadline_s}`, `phase`, `status`, `game_over`.

If an agent misses its deadline (default 90 s, `--deadline`), the server uses a safe default move and shows a red line in the feed. Agents can crash and reconnect: their memory lives on the server.

## Personalities (bookkeeping)

- **9 traits, 0–10:** kindness, foresight, confidence, leadership, trust (personality); friendly, sarcasm, openness, pedantic (communication). Each value becomes a low (0–3), **medium (4–6)** or high (7–10) behaviour line in `server/traits.py`. Games and homerooms use the same text.
- **Where they come from:** the player creator in the browser (or `--roster agents.json`). Each player has a name, number (1–999, unique), colour, face icon and the 9 trait values.
- **Frozen roster:** the first time a tournament starts, the cast is frozen into `tournaments/<name>/roster.json` with a SHA-256 hash. The server checks the hash before every phase and refuses to continue if it changed.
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

## Alliances tab

Click **🤝 Alliances** next to ⚙ Setup (key **A**). It shows, live and in replays:
- **Groups:** every homeroom group with its members' faces, when it formed, who joined, left or was eliminated, and whether it dissolved. Group colours match the homeroom board.
- **Tug of War teams:** both sides, and any alliance that was split across the rope.
- **Private trust marks:** a grid of who marked whom as ally / neutral / enemy (gold outline = mutual allies). Only the marking agent and spectators can see these.
- **Timeline** of every alliance change.

## Useful options

| Where | Option | What it does |
|---|---|---|
| launch.py | `--roster FILE` | skip the player creator and use a JSON cast |
| launch.py | `--mock` | preselect Mock brains (free test run) |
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

You can also run the pieces by hand: `python -m server --roster agents.json --tournament x --no-spawn`, then in other terminals `python -m agent --id 218`.

**UI keys:** **R** confessionals · **P** private channels (team chat, bribes, DMs, mingles) · **T** personality table · **A** alliances · **Esc** closes the player creator.

## Homeroom code (from the homeroom team)

`server/homeroom/` holds the homeroom team's files: `map_grid.py`, `movement.py`, `turn_log.py`, `personality.py` and `social_tools.py`. Their rules are unchanged. See `server/homeroom/CHANGES.md` for exactly what was changed and why (the async conversion, shared trait text). `server/games/homeroom.py` is the adapter that runs their code inside the tournament.

## Troubleshooting

- **Red "Agent problem" lines:** the agent's own terminal shows the reason (API error, refusal, timeout). Add `--debug` for full transcripts.
- **An agent window shows "API check failed":** check `ANTHROPIC_API_KEY`, your Console credits and the model name.
- **"roster.json was modified":** personalities can't change mid-tournament. Restore the file or use a new `--tournament` name.
- **Port in use:** `--port 8770`.