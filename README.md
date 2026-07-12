# Terraforming Mars Trainer

CLI for inspecting **and playing** a live game on the open-source Terraforming
Mars app, so an AI assistant can coach you (analyze, recommend, explain) or
pilot the game directly through the same unauthenticated API the browser uses.

Upstream game source (API reference): https://github.com/terraforming-mars/terraforming-mars

## Setup

One-time, per game — paste your **player link** (the URL with `?id=p...`):

```
python3 tfm.py set-id 'https://tfm-community.herokuapp.com/player?id=pXXXXXXXXXXXX'
```

This stores the base URL and player id in `config.json` next to the script.
When you start a new game, run `set-id` again with the new link.

## Commands

| Command | Shows |
|---------|-------|
| `python3 tfm.py` (or `status`) | Generation/deadline, global parameters with steps remaining, TR/VP, resources & production, tags, played cards |
| `python3 tfm.py hand` | Cards in hand sorted by cost |
| `python3 tfm.py actions` | Exactly what the game is waiting for (playable cards, card actions, standard projects) |
| `python3 tfm.py board` | Hex map: placed tiles + placement bonuses per space |
| `python3 tfm.py log [N]` | Last N game-log entries (default 30) |
| `python3 tfm.py json [--out FILE]` | Raw player-view JSON for deep inspection |
| `python3 tfm.py brief` | One-call snapshot: status + hand + pending options (cheapest session re-orientation) |
| `python3 tfm.py opts` | Compact numbered list of what the game is asking right now |
| `python3 tfm.py spaces` | Pending tile-placement choice annotated with bonuses, ocean-adjacency MC, neighboring tiles |
| `python3 tfm.py do <verb> ...` | Submit a move by name (index-shift-proof): `buy [cards]`, `pass`, `heat`, `greenery <space>`, `play <card> [ti=N steel=N]`, `sp <name>`, `action <card>`, `sell <cards>`, `place <space>`, `choose <i>` |
| `python3 tfm.py submit '<json>'` | Submit a raw InputResponse (fallback; payment dicts auto-zero-filled, runId auto-added) |
| `python3 tfm.py watch [--once] [--interval S] [--timeout S] [--on change\|generation]` | Poll for changes and print each new game-log entry live; `--once` exits after the first change (exit 0) or on timeout (exit 2) — useful for hooking an assistant wake-up. `--on generation` still logs every action but exits only when the generation rolls over or the game ends (per-generation review instead of per-action) |

## Coaching workflow

1. Open your game in the browser as usual.
2. Ask Claude things like:
   - "What should I do this action?" (Claude runs `status` + `hand` + `actions`)
   - "Plan the rest of this generation for me."
   - "Review my last generation — what did I misplay?" (`log`)
   - "Where's the best greenery spot?" (`board`)
3. Make the move in the browser yourself; the script is read-only.

## Notes

- Works with both API generations: current upstream (e.g.
  `terraforming-mars.herokuapp.com`, nested `game`/`thisPlayer` payload) and
  older forks (e.g. `tfm-community.herokuapp.com`, flat payload) — a
  normalization layer flattens the new shape.
- `watch` is polite to free community servers: on current upstream it polls
  the ~15-byte `/api/waitingfor` endpoint with the spectator id (the same
  thing the official web client polls, but 10s instead of 5s) and fetches the
  full state only on `REFRESH`; on older forks (no spectator support there)
  it falls back to polling the current generation's log slice (~a few KB)
  instead of the ~50 KB player view.
- The API endpoints used: `GET /api/player?id=` (full player view),
  `GET /api/game/logs?id=` (game log), `GET /api/waitingfor?id=` (change
  poll). All are unauthenticated — anyone with the player link can read the
  game, which is how this works.
- Solo rules reminder: win by maxing temperature (+8°C), oxygen (14%) and
  oceans (9) before the end of generation 14 (shown in `status`).
- Card details (tags, effects) aren't in the API payload; the assistant
  knows the card pool, or see the upstream repo's card data under
  `src/server/cards/`.
- `upstream/` is an optional shallow clone of the game source, used as an API
  and card-data reference (~200 MB, gitignored). Recreate it anytime with
  `git clone --depth 1 https://github.com/terraforming-mars/terraforming-mars.git upstream`.
- `config.json` is gitignored too: the player id in it grants full play
  access to that game, so don't commit or share it.
