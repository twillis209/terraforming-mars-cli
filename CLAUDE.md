# Terraforming Mars Trainer — Agent Guide

Purpose: help the user play/train at Terraforming Mars on the open-source app
(https://github.com/terraforming-mars/terraforming-mars) by reading live game
state through `tfm.py` and giving move recommendations with reasoning.

## How to read the game

All commands run from this directory; config (`config.json`) holds the server,
configured players, and current selection. If the user gives a player link,
run `python3 tfm.py set-id '<link>'`. For multiplayer, prefer the game/homepage
link: `python3 tfm.py set-id '<game-link>'` discovers every player. Multiple
explicit player links are also accepted by one `set-id` command.

- `python3 tfm.py players` — list configured players and which ones have
  pending input. Use `python3 tfm.py --player <index|name|color|id> <command>`
  to target one command, or `python3 tfm.py use <selector>` to persist the
  selection. Always verify the selected player before submitting multiplayer
  moves.
- `python3 tfm.py status` — always start here: generation vs. solo deadline,
  global-parameter steps remaining, resources/production, tags, played cards,
  and the multiplayer scoreboard.
- `python3 tfm.py hand` + `python3 tfm.py actions` — before recommending a move.
  `actions` is the source of truth for what is currently legal (includes
  calculated costs after discounts).
- `python3 tfm.py board` — for tile-placement decisions (bonus codes:
  St steel, Ti titanium, Pl plant, Cd card, Oc ocean, He heat, $$ MC).
- `python3 tfm.py log 40` — to review recent play or reconstruct what happened.
- `python3 tfm.py json --out /tmp/state.json` — raw player view when a field
  isn't surfaced by the formatted commands.
- In multiplayer, `python3 tfm.py watch --timeout 3600` watches the persisted
  selection and exits when that player has any `waitingFor` input (including
  an optional action) or the game ends. It returns immediately if input is
  already pending. Use `--player <selector>` only for a temporary
  command-scoped override, and re-arm the watcher after each move.
- In solo, `python3 tfm.py watch --once --timeout 550` retains the first-change
  default. Use `--on actionable` explicitly to wait for input, or `--on change`
  to force first-change behavior in multiplayer.
- Preferred for per-generation coaching:
  `python3 tfm.py watch --once --interval 15 --timeout 3600 --on generation`
  — every action is still printed to the task output file as it happens, but
  the script exits (waking the agent) only on generation rollover or game
  end. On wake-up: read the accumulated output for the full generation's
  moves, review them, then re-arm the watcher.
- COACH MODE ONLY: do not arm `watch` while playing in autopilot mode — your
  own submits trigger it, producing spurious wake-up notifications. Kill any
  running watcher (TaskStop) before taking the controls.

## Playing moves (autopilot / confirm-then-submit)

The toolkit can submit moves via `POST /player/input` (same endpoint as the
browser). The server rejects illegal inputs with no state change, so a bad
submit is harmless — read the REJECTED message and retry.

- **Always use `do` verbs, not raw or-indexes**: option indexes shift after
  every action (used blue actions disappear, heat/plant converts appear and
  vanish). `do` resolves the option by title at submit time.
  `python3 tfm.py do pass|heat|buy [cards]|greenery <sp>|play <card> [ti=N]|sp <name>|action <card>|sell <cards>|place <sp>`
- `opts` = compact list of current options; `spaces` = pending placement
  choice annotated with bonus + ocean-adjacency MC + neighboring tiles.
  Every `do`/`submit` already prints the new log entries and next options —
  usually no follow-up read is needed (pending space prompts come
  pre-annotated, and unaffordable play/SP options are marked `!`).
- Placement checklist: placement bonus, +2 MC per adjacent ocean, adjacency
  wanted by cards in hand (e.g. Mining Area needs steel/ti bonus next to own
  tile), greenery-adjacency rule. The server's `spaces` list is authoritative;
  don't trust hand-derived adjacency.
- Mid-move sub-prompts happen (e.g. temperature milestones grant a free
  ocean): after each submit, read the `next:` line before assuming the
  or-menu is back.
- Autopilot loop per generation: `do buy` (research) -> convert heat/plants
  when available -> cheapest parameter steps per MC (pump 8 < asteroid 14 <
  SP greenery 23) -> `do pass`. Re-check `opts` whenever rejected.
- Solo economy: income = TR + MC production; each param step = +1 TR.
  Temperature milestones at -24/-20 (+1 heat prod) and 0C (free ocean).

## Coaching conventions

- In coaching mode (user plays in browser), recommend and explain; the user
  executes. In autopilot mode (user opted in), submit moves directly.
- Card names in the API are display names; card effects/tags are not in the
  payload. Use `python3 tfm.py card <name>` (fuzzy match against the bundled
  `cards.json`: cost, tags, requirement, VP, full rules text) instead of
  relying on memory — research-phase buy prompts already print each offered
  card's rules text inline. `cards.json` covers project/prelude cards for
  base + all expansions (not corporations); regenerate it with
  `extract_cards.py` if the pool ever looks stale.
- Solo mode: all three global parameters must be maxed by end of
  `lastSoloGeneration` (usually 14). Weigh every move against remaining
  steps-per-generation needed; engine-building has no value if the clock
  runs out.
- When training (not just advising): ask the user what they're considering
  first, then compare their line vs. yours and explain the delta.
