# Agentic Squid Game: three standalone rounds

Each game runs on its own with Claude Haiku agents and a live 2D pygame view.

| Script | Round | Default |
|---|---|---|
| `red_light_green_light.py` | Silent turn-based Red Light, Green Light. Agents pick 0–3 steps and can **shove** nearby players | 8 players |
| `tug_of_war.py` | Team tug of war with hidden strength commits and secret bribes. Captain = highest Leadership | 8 players, 2 teams |
| `final_vote.py` | Statements, secret DMs and votes on a tower; the jury picks the winner | 5 finalists + 3 jurors |

## Setup

**Windows:** double-click **`setup_env.bat`** (one time). It:
- finds Python 3.13, installing it with the Python install manager (`py install 3.13`) if it's missing
- creates a `.venv` folder
- installs `anthropic` and `pygame-ce` into it

Your global Python (e.g. 3.15) isn't touched.

Then, in a terminal in this folder:

```bat
set ANTHROPIC_API_KEY=sk-ant-...
run.bat red_light_green_light.py --agents agents.json --players 8
run.bat tug_of_war.py --agents agents.json --players 8
run.bat final_vote.py --agents agents.json --players 5 --jury 3
```

`run.bat` uses the `.venv` Python automatically. Or activate it once per terminal with `.venv\Scripts\activate`, then use `python ...` as normal. In PowerShell, set the key with `$env:ANTHROPIC_API_KEY="sk-ant-..."`.

**Mac/Linux:** `./setup_env.sh`, then `source .venv/bin/activate` and `export ANTHROPIC_API_KEY=...`.

To start over, delete the `.venv` folder and run the setup again.

## Personalities

Every agent has 8 traits from 0 to 10:

| Personality traits | Communication traits |
|---|---|
| Kindness, Foresight, Confidence, Leadership, Trust | Friendly, Sarcasm, Openness |

Each value is turned into a behaviour instruction in the agent's system prompt: low (0–3), medium (4–6) or high (7–10). For example, Kindness 1 reads "you feel nothing about hurting rivals", while Kindness 9 reads "you hate hurting others". The descriptions live in `TRAITS` at the top of `common.py`, so you can edit the wording there.

**Three ways to set them:**

1. **Edit `agents.json`**, which has 12 example archetypes (The Saint, The Snake, The Strategist...).
2. **Run `python make_agents.py my_team.json`** to type in each agent's traits interactively (Enter = 5, `r` = random).
3. **Leave out `--agents`** to give every agent random traits.

File format (traits not listed default to 5; `name` and `number` are optional):

```json
{"agents": [
  {"name": "The Saint", "number": 456,
   "traits": {"kindness": 10, "foresight": 4, "confidence": 5, "leadership": 6,
              "trust": 9, "friendly": 10, "sarcasm": 0, "openness": 9}}
]}
```

**Choosing Tug of War sides:** add `"team": "triangle"` or `"team": "circle"` (or `1` / `2`) to an agent. Agents without a `team` are shuffled onto whichever side needs players, so you can fix just a few. Each side's captain is its highest-Leadership member. Uneven teams are allowed, with a warning.

Or set sides on the command line (this overrides the file): `run.bat tug_of_war.py --agents agents.json --players 8 --triangle 218,199,212,101 --circle 456,001,120,067`. Players you leave out are filled in automatically. Other games ignore `team`. `strategists_vs_saints.json` is an example: 4 Strategists on TRIANGLE vs 4 Saints on CIRCLE.

Games use the agents **in file order**. If you leave out `--players`, every agent in the file plays. In the Final Vote, the first `--players` agents are finalists and the next `--jury` are jurors. You can use a different file for each game.

## Red Light, Green Light rules

- 20-cell track, 15 turns. No talking.
- **Only the first N players across the line survive** (`--slots N`; default is half the players, rounded up; `--slots 0` = unlimited). Once the slots are full, everyone still racing is eliminated.
- Each turn, every agent secretly picks **0–3 steps** and optionally **one player to bump/shove** (anyone within 1 cell).
- **Shove effects:**
  - The victim is knocked back 2 cells. On red, being shoved adds +50% chance of being spotted.
  - **Springboard:** the shover gains +1 cell on top of its steps.
  - Shoving counts as +1 step of movement for the shover when the doll checks on red.
- Chance of red = 10% + 10% for each green in a row. Chance of being spotted on red: 1 step 20%, 2 steps 50%, 3 steps 100%.
- If more players cross on one turn than there are slots left, those who would have gone furthest get the slots.

## Match records (season history)

When a game ends, it writes a **turn-by-turn record** of what every player did:

- `records/<season>/match_NN_<game>.txt`: this match only.
- `records/<season>/history.txt`: every match so far this season, appended in order.

| Game | Record contents |
|---|---|
| Red Light, Green Light | every turn: light colour and red chance; each player's steps, who they bumped or were bumped by, cell before→after, and the result (spotted, got away with moving on red, crossed). Then final standings. |
| Tug of War | every pull: rope position, each team's team chat, bribe offers with the pitch and the answer, **each player's commit**, the result, and everyone's remaining strength. Then final standings. |
| Final Vote | every round: public statements, **secret DMs**, **who voted for whom**, votes received, who was voted out. Then jury questions and answers, closing speeches, **each juror's vote**, and the winner. |

**Post-match reveal.** Secret actions (commits, team chat, DMs, individual votes) are revealed in the record after the match. Agents are told this in the rules ("your reputation follows you"), so they play knowing their secrets come out later. Use `--hide-secrets` to keep these out of the record instead; agents then aren't told about a reveal. Confessionals are never included.

**Agents read it.** At the start of every game, the season history is added to each agent's system prompt, and agents are told to use it to judge who keeps their word, whom to trust, team up with or target, and how to talk to each player. Players are identified by number, so use the same `agents.json` all season. The newest ~24,000 characters are included (about 2–4 matches); change that with `--history-chars`. The system prompt is sent with **prompt caching**, so repeating the long history on every call costs much less.

| Flag | What it does |
|---|---|
| `--season NAME` | which season to read and write (default `season1`) |
| `--fresh` | start the season over (the old `history.txt` is archived, not deleted) |
| `--no-history` | agents don't read past matches |
| `--no-record` | don't save a record of this match |
| `--hide-secrets` | the record leaves out secret actions |
| `--history-chars N` | how much history agents read (default 24000) |

## Options (all games)

| Flag | What it does |
|---|---|
| `--agents FILE` | personality file |
| `--players N` | number of agents (Tug of War needs an even number) |
| `--mock` | random agents, no API calls; use it to test the visuals for free |
| `--headless` | no window, prints the game to the console |
| `--model ID` | override the model (default `claude-haiku-5-5`, or set `SQUID_MODEL`) |
| `--seed N` | reproducible randomness |
| `--speed X` | animation speed multiplier |
| `--debug` | record every agent API call in full (prompt, raw reply, stop reason, tokens) to `logs/*_debug.txt`, and print each decision + confessional in the terminal |
| `--fallback-model MODEL` | if the API safety filter refuses a call, retry that agent with this model (e.g. `claude-sonnet-5-5`) |
| `--thinking` | let Haiku think before each action (slower and pricier; off by default) |
| `--traits-overlay` | start with the personality table open |
| `--jury N` | Final Vote only: jurors who start already eliminated |

## Controls

- **T**: personality table (all agents' traits)
- **R**: show/hide confessionals (and thinking, with `--thinking`)
- **P**: show/hide private channels (team chat, bribes, DMs)
- **SPACE**: pause
- **Mouse wheel**: scroll the feed
- **ESC**: quit

## How the agents work

- Every action is a forced tool call with a JSON schema, so answers always parse. Invalid values are clamped. After 3 failed calls the agent takes a safe default action.
- Each action includes a short in-character **confessional** (a line to the "confession camera" about the move). Other agents never see it.
- To see the model's actual thinking, run with `--thinking`. This uses the API's built-in thinking, and the summarized thinking appears in the feed after `[thinking]`. Don't ask agents to write out their internal reasoning in a tool field: the API blocks that as `reasoning_extraction` (see Troubleshooting).
- Simultaneous secret moves run as parallel API calls.
- Each agent keeps private notes (DMs and bribes it received) and gets them in later prompts.
- Every event is written to `logs/<game>_<timestamp>.jsonl`.

## Troubleshooting

- **`pip install` fails building pygame (`No module named 'distutils.msvccompiler'`):** classic `pygame` has no installer for Python 3.14+, so pip tries to compile it and fails. The requirements now use **pygame-ce**, a drop-in replacement with builds for new Python versions. If you have both installed, remove classic pygame: `pip uninstall pygame`, then `pip install -r requirements.txt`.

- **See exactly what an agent was told and what it answered:** add `--debug`. A cheap test is `python red_light_green_light.py --agents agents.json --players 2 --debug --headless`.

- **Agents never move / everyone does nothing:** an agent whose API call fails 3 times falls back to a safe default (0 steps, 0 strength). API problems now show as red **"API problem"** lines in the feed and as `[API]` lines in the terminal, so check those first.
- **Thinking is off by default.** Haiku 5.5 thinks before answering by default, and that thinking counts against `max_tokens`. In earlier versions this could use up the budget before the agent submitted its move. So the games send `thinking: disabled` by default. Use `--thinking` to turn it back on (summarized thinking is shown in the feed), which raises `max_tokens` to 6000.
- **Startup check:** before a game starts, one tiny API call checks your key, credits and model name, and stops with the exact error if something is wrong.

- **`stop_reason=refusal` in the debug log:** the API's safety filter blocked the request before the model answered, so the action is empty. The filter's `category` and `explanation` are logged as `STOP DETAILS`. Refusals show as red lines and are never counted as a real move. Prompts use neutral game wording ("eliminated", "bump", "vote out") to avoid this. If refusals persist, try `--fallback-model claude-sonnet-5-5`.

- **`category=reasoning_extraction` refusals:** an earlier version required every action to include the agent's "private thinking" in a `reasoning` field. The API blocks this pattern because it looks like harvesting the model's reasoning, which Anthropic's terms restrict. The games now ask for an in-character confessional instead, and offer `--thinking` for real thinking. `--fallback-model` deliberately doesn't kick in for this category.

## Files

- `common.py`: traits, agent wrapper, shared state/log, pygame viewer
- `agents.json`: example personalities; `make_agents.py`: interactive builder
- one script per game; rules are in the `RULES` string at the top of each
