# Changes made to the homeroom team's files

The homeroom rules (map, movement, alliances, groups, marks, mingle) are **unchanged**. Every change is marked `# ASYNC` in the code. `main_original_reference.py` is the original `main.py`, kept for reference; the tournament doesn't use it (`server/games/homeroom.py` replaces it).

## Why
In the tournament, each agent's brain runs in its own process. A `mingle` needs replies from two agents in the middle of one action, so the server has to **wait for network answers without freezing**. In Python that means `async`/`await`, and anything that waits must itself be `async`.

## turn_log.py (Person A)
- `execute_round` is now `async def`. It `await`s tools that are async (like `mingle`); `move` is unchanged.
- New optional argument `on_event=None`: called after every action. The tournament uses it to update the live UI. It does nothing if not passed.

## personality.py (Person B)
- `ask_llm`, `choose_actions` and `choose_spawn` are now `async def` and `await` the model call.
- The model function may now take `kind=` and `agent_id=` (so the server knows which agent process to ask). Plain `llm(system, user)` functions still work.
- `build_prompt`: when running inside the tournament, trait lines come from `server/traits.py`, the single shared text for all phases. **Medium values (4–6) now get their own line** (requested), and `pedantic` is included. Run on its own, the file uses its original `TRAIT_LINES`.

## social_tools.py (Person B)
- `_mingle_reply` and `mingle` are now `async def` and `await` the replies.

## Outside these files (in the adapter)
- **More spawn spots:** the map has 8 spawn spots. With more agents, extra free floor tiles are added to the world's own copy of the spots; the module constant isn't changed.
- **Lie vs bump:** `resolve_spawns` flags `betrayed` when an honest agent is only moved off a taken spot. The tournament record compares what the agent *declared* with what it *committed*, so it can tell "lied about the spot" apart from "moved off a taken spot". Consider fixing this in `resolve_spawns` itself.
- **Agent ids:** agents are `p` + player number (e.g. `p218`). Traits are passed as `value / 10`, so your 0–1 code works unchanged.
