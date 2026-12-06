# Terraforming Mars CLI — Agent Guide

## Purpose

Use `tfm.py` to inspect live games on the open-source
[Terraforming Mars app](https://github.com/terraforming-mars/terraforming-mars),
then explain, recommend, or execute moves with clear reasoning.

## Documentation rules

- Keep this file task-oriented, structured, and under 200 lines.
- `README.md` is for users: product value, setup, example prompts, and safety.
- CLI commands and workflows are for agents. Keep them here; do not bloat the
  README with command reference or implementation details.
- Do not add or maintain automated test files. Verify changes with focused CLI
  smoke commands against safe or mocked scenarios instead.

## Session setup

- Run commands from the repository root.
- Extract the `p...` ID from the user's player link and pass it to every network
  command as `--player-id <p...>`. Never store credentials or player selection.
- The default server is `https://terraforming-mars.herokuapp.com`. An optional
  `config.json` may contain only `{"base_url": "https://example.com"}`.
- `upstream/` is a local, gitignored reference checkout of the source deployed at
  `https://terraforming-mars.herokuapp.com`; use it to inspect upstream behavior
  and API contracts without relying on memory.

## Create a game

- Creation has no default player count. Always pass `--players N` where N is
  1–6: `python3 tfm.py create --players 2`.
- The safe default is Tharsis, base cards only, no draft, no expansions, and no
  gameplay variants. Unnamed seats receive deterministic names and colors.
- Name seats with repeated `--player NAME[:COLOR]`, for example:
  `python3 tfm.py create --players 2 --player Alice:red --player Bob:green`.
- Override any browser create-game field with repeatable dotted `--set` values:
  `--set expansions.prelude=true --set board=hellas --set draftVariant=true`.
  Values are parsed as JSON when possible; strings need no quotes unless the
  shell requires them.
- The request carries both `board` (older servers) and `boards` (newer servers,
  which pick one at random). `--set board=X` sets both; `--set 'boards=["X","Y"]'`
  allows a random pick, and older servers use its first entry.
- For many options, pass a partial JSON object with `--options FILE` (or `-` for
  stdin). It is recursively merged over safe defaults; arrays replace. Repeated
  `--player` entries replace its player list, and `--set` applies last.
- Use `--dry-run` to inspect the complete request without creating a game.
  Creation is a server-side side effect; submit only when the user asked for it.
- Success prints the homepage, spectator link, and every private player link.
  Give each agent only its own player link.

## Inspect the game

- Start with `python3 tfm.py --player-id <p...> status` for generation, solo
  deadline, global parameters, resources, production, tags, cards, and scores.
- Before recommending a move, run `hand` and `actions`. `hand` includes cards
  already kept during the current draft; `actions` is authoritative for legal
  moves and discounted costs; `opts` gives the compact option list.
- Use `board` for tile decisions and `spaces` for pending placements. Bonus codes:
  `St` steel, `Ti` titanium, `Pl` plant, `Cd` card, `Oc` ocean, `He` heat, `$$` MC.
- Use `log 40` for recent play or `json --out /tmp/state.json` for unsurfaced state.
- Use `python3 tfm.py card <name>` for bundled card rules; it needs no player ID.
  Do not rely on memory. `cards.json` covers project and prelude cards, not
  corporations; regenerate it with `extract_cards.py` if stale.

## Watch for changes

- Multiplayer: `python3 tfm.py --player-id <p...> watch --timeout 3600` exits on
  required input or game end, and returns immediately when required input is
  already pending. Optional inputs remain visible while the watcher stays armed.
- Solo first-change behavior requires `--once`. Use `--on actionable` to wait for
  required input or `--on change` to force first-change behavior in multiplayer.
- Generation coaching:
  `python3 tfm.py --player-id <p...> watch --once --interval 15 --timeout 3600 --on generation`.
  On exit, review the accumulated generation output, then re-arm the watcher.
- Never run `watch` during autopilot: submitted moves trigger false wake-ups. Stop
  any active watcher before taking control.

## Advise or play

- In coaching mode, recommend and explain; the user executes. In autopilot mode,
  submit only after the user opts in.
- Use stable `do` verbs, never raw option indexes; indexes shift after every action.
- Prelude setup: `do start CORPORATION PRELUDE PRELUDE [PROJECT ...]`; then play
  each selected Prelude with `do prelude CARD`, resolving its prompts before the next.
  Other common verbs include `do pass`, `do heat`, `do buy [cards]`,
  `do draft <card>`, `do greenery <sp>`, `do play <card> [ti=N]`, `do sp <name>`,
  `do action <card>`, `do sell <cards>`, and `do place <sp>`.
- During a mandatory research draft, use `do draft <card>` and refresh after each
  pick. An optional repick is informational; `watch` continues until the next
  mandatory pick. Use raw `submit` only to deliberately change an accepted pick.
- `do play` spends MC unless resource overrides are explicit. If MC alone is
  insufficient, pass eligible `steel=N`, `ti=N`, `heat=N`, or `plants=N` values.
- Illegal submissions leave state unchanged. Read `REJECTED`, refresh `opts`, and
  retry. Each `do` or `submit` prints new logs and next options.
- Always read `next:` after submitting; a move may open another prompt before the
  option menu returns.
- For placements, check the space bonus, +2 MC per adjacent ocean, card adjacency,
  and greenery adjacency. Trust `spaces`, not hand-derived eligibility.
- During training, ask what the user is considering, compare it with the best line,
  and explain the difference.

## Solo priorities

- Max all global parameters by `lastSoloGeneration` (usually generation 14).
  Judge engine-building against the remaining steps per generation.
- Income is TR plus MC production; each parameter step adds 1 TR. Temperature
  milestones at -24°C and -20°C add heat production; 0°C grants a free ocean.
- Typical generation loop: buy cards, convert heat/plants, take the cheapest useful
  parameter steps, then pass.
