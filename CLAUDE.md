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

- Run commands from the repository root. Extract the `p...` ID from the user's link and pass it to
  every network command as `--player-id <p...>`. Never store credentials or player selection.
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

## Run the headless bot

`tfmbot.py` plays one seat on its own until the game ends, one structured Claude
call per decision. Use it against a local server (`config.json` `base_url`), not
the public one.

- Local server: in `upstream/` (the clone above), with Node 26: `npm ci && npm run
  build`, then `HOST=localhost npm start` (port 8080; set `HOST` explicitly because
  conda exports a non-resolvable one). Point the CLI at it with `config.json`
  `{"base_url": "http://localhost:8080"}`.
- Set up once: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
  Run the bot with `.venv/bin/python` (a conda base env's old `brotli` breaks the SDK).
- Play a seat: `.venv/bin/python tfmbot.py --player-id <p...>`. One process per seat;
  run it in the background and keep it running until it exits.
- Choosers: `--chooser llm` (default; strong `--strong claude-sonnet-5-5` for card
  buys, drafts, corporation and the turn's action, cheap `--cheap claude-haiku-5-5`
  for the rest), `random --seed N` (free baseline, coverage runs) or `first`.
- `--dry-run` resolves the pending prompt, prints the response and submits nothing.
- `--prompt economy` swaps the strategy section of the system prompt (an experiment;
  `default` is unchanged). Compare variants with `tournament.py`.
- `--aids playable,awards,cities` adds decision-time facts to what the model sees
  (card playability/requirements; award standings; best city spaces). Experiments;
  none by default. Code: `bot/aids.py`.
- `--search` (localhost only): at the action menu from `--search-from-gen G`
  (default 4) the strong model ranks up to 3 candidate actions, `--playouts N`
  (default 16; 0 = rank only, no simulation) rule playouts each judge them on the
  playout server, and search overrides the model's first choice only on a gap of
  2 SE and at least `--min-gap` VP (default 3). Playout rule players take a random
  action 15% of the time; replicate k of every candidate shares one seed.
  Needs the playout server up and the game created with `--set undoOption=true`
  (it exits 1 otherwise). Log `ranked` is the model's order, `order` what was built.
  Failures fall back to the model's pick. Log field `search`. Code: `bot/search.py`.
- `--chooser rule --search` is rollout search with no model: `--search-propose all`
  plays out every menu move (the rule player's own pick first; `--max-candidates N`
  caps the list) and `--search-select best` takes the highest mean. Those are the
  defaults for non-LLM choosers; the LLM path defaults to `rank` and `override`.
  `--playout-epsilon` (default 0 for rule, 0.15 for LLM) sets the stand-ins' random rate.
- `--chooser sim --sim-player plan:16:2|learned|fairflat:16|flat:16|uct:256` searches on the in-process simulator
  (`sim/`, the upstream engine driven directly; about 100 rule playouts/s per core).
  Same requirements as `--search`; the policy also answers follow-up prompts. Add `+buy[:N]` to
  a player to search research buys too, `+buyall[:N]` for the corporation and opening hand
  as well (`learned+buyall`, `fairflat:16+buyall`; also in the arena). Code: `sim/buy.js`.
  `plan:N[~G][:Z]` plays the learned policy's move unless N playouts (stopped G generations on, judged by `sim/value.js`) beat it by Z standard errors.
- Human against bot, no API cost: `scripts/setup-bot` once (server clone and build, venv,
  config), then `scripts/play-bot [--expansions [--draft]] [--second]` starts the server if needed, creates a game,
  starts the bot on the other seat and opens the player link on the one-screen page (`ui/`, built from
  `upstream/` by `node ui/build.mjs`, port 8088; `--classic` = the game's own page; `--server-only` = start the servers, no game).
- Share a finished human game: `scripts/share-game --dry-run`, show the user the preview, ask for
  comments and permission (a public GitHub issue under their name), then `--note "..." --yes`.
  Never pass `--yes` without their agreement. `--save` writes a file; `--unpack ISSUE DIR` reads one back.
- Arena, no server (`--setup full` = Corporate Era, Prelude and Colonies, the only expansion mix the
  simulator bot plays; `--setup draft` adds a draft each generation): `$TFM_NODE sim/arena.js --a flat:16 --b rule --pairs 50` plays
  mirrored pairs between `random`, `rule`, `flat:N`, `uct:B[:c]` in worker threads.
  Needs Node 22+ (the launchd agent's node; the shell default is older).
- `--max-cost USD` (default 10) caps estimated spend per seat, counted from that
  seat's log, so a restart doesn't reset it.
- Logs: one console line per decision; JSONL in `logs/<spectatorId>-<color>.jsonl`
  (choices, reasons, tokens, cost, retries, fallback use, bot `version` and `player`).
- Exit codes: 0 game over; 1 unrecoverable (message says why); 2 unknown submit
  outcome; 3 cost cap. Rejected moves are retried twice; an unreachable server is
  retried for 60 s.
- Code: `bot/resolve.py` (prompt types → questions), `bot/payment.py` (fixed
  payment rule), `bot/llm.py` (models, prompt, fallback), `bot/context.py`.
- Playout server: a second, throwaway server on a RAM disk for search playouts,
  `http://localhost:8081`, database `/Volumes/TFMPlayout/work/db/game.db`. Manage
  it with `scripts/playout-server start|stop|status|wipe` (`start` is idempotent;
  `stop` kills node and detaches the disk; `wipe` is stop then start). Point the
  CLI at it with `TFM_BASE_URL=http://localhost:8081` (overrides `config.json`).

## Run a tournament

`tournament.py` plays two bot configurations against each other to measure
strength. Each deal is played twice with seats swapped (game 2 clones game 1's
start), so deal luck and first-player advantage cancel.

- Configurations: named `tfmbot.py` flag lists in `tournament-configs.json`
  (not `--player-id`, `--log` or `--max-cost`). Add one per experiment.
- Run: `.venv/bin/python tournament.py --a sonnet --b haiku-only --deals 20`.
  Options: `--parallel 8` games in flight, `--poll 0.5` s seat polling,
  `--seat-cost 3` USD per seat, `--max-cost 30` USD for the whole run directory across resumes,
  `--game-timeout 3600`, `--out DIR` (default `tournaments/<A>-vs-<B>/`),
  `--set KEY=VALUE` (repeatable) create options for both games of every deal;
  search configs (`haiku-search`, `haiku-rank`, `rule-search*`) need `--set undoOption=true`.
- Rerun the same command to resume; raise `--max-cost` to continue past the cap.
  `--report-only` reprints the report.
- Read the report's interval: if it spans 0 there is no detectable difference.
  Check failed games per side; uneven failures can bias the result.
- The server must stay up for hours: it runs as launchd agent
  `com.twil15.tfm-server` (log `/tmp/tfm-server.log`).
