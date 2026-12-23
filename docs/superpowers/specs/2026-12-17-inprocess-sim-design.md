# In-process simulator and search (design)

Date: 2026-12-17. Branch `fast-sim` (from `playout-search`).

## Why

Search through the playout server manages about 5 playouts a second (8 workers,
HTTP plus a database write per move). That rules out MCTS and makes every
experiment take hours. The upstream engine itself is fast: driven directly from
Node it copies a position in about 1 ms and plays a game out in 11–15 ms.

The aim is still an AI for the open-source app. The simulator is the app's own
compiled engine (`upstream/build`), not a reimplementation.

## What the spike established (2026-12-17, throwaway code in `/tmp/tfmbot/simspike/`)

- Speed, one core, random moves: 81 playouts/s from generation 5, 62/s from
  generation 1; 500 of 500 finished in each case. Clone 0.8–1.0 ms.
- Fidelity: four rule-player games recorded on the playout server (from saves
  3, 60, 89 and 121 of `g47695ca4b0f1`; 55–147 moves each) replayed in-process
  move for move: every move accepted, final scores identical.
- What the replay needed: `Database.instance` replaced by a no-op stub before
  anything else loads; `globalInitialize()`; `Game.deserialize(save)`; per move,
  drop `requestId`/`runId` from the body, clear tableau card warnings and
  `additionalProjectCosts` (as the route does), then `player.process(body)`.
- A first run showed 104 against 30 VP for the two seats. Cause: the spike's
  home-made random number generator. With `Math.random` it is 74 against 76.

## Goals, non-goals

- Goal: playouts at least 100 times faster than the server path, measured.
- Goal: an arena that plays whole games between non-LLM players in-process, so
  a 20-pair comparison takes minutes.
- Goal: flat rollout search, then MCTS (UCT), on that simulator.
- Goal: the same search usable by `tfmbot.py` on the real server, so it can
  play Haiku, Sonnet and a human.
- Non-goal (this plan): fair hidden information. Clones keep the save's deck
  and hands, as before. Reshuffling hidden cards per playout is now cheap and
  is the next step after this plan.
- Non-goal (this plan): a learned evaluation function. The arena will supply
  far better training games for it than the LLM logs.
- Anti-goal: editing anything under `upstream/`, or touching either server's data.

## Approaches

1. **Drive `upstream/build` directly from our own Node code** (chosen). Real
   rules, proven by the replay check, no upstream changes.
2. Keep the HTTP server, speed it up (in-memory database, batching). Still a
   request per move; perhaps 5–10 times faster, not 100.
3. Another simulator (TAG, or our own). Different rules implementation;
   rejected because the target is this app.

## Design

Plain CommonJS JavaScript in `sim/`, no build step, run with the Node the
server uses (Node 22+; the shell default here is v20, so the launcher takes
`TFM_NODE` or falls back to the launchd agent's node and fails loudly).

- `sim/engine.js`: loads the build with the database stub; `load(save)` gives
  a game; `waiting(game)` lists players with pending input; `apply(player,
  body)` mirrors the route; `scores(game)`. New games for the arena come from
  the engine's own game creation with a seed, base game, Tharsis, two players.
- `sim/moves.js`: turns a pending input into complete response bodies.
  `candidates(player)` at the action menu gives one move per playable card,
  standard project and other option (no Undo, no Sell patents), the same set
  as `bot/search.py`. Sub-choices are filled by a policy.
- `sim/policies.js`: `random` and `rule`. `rule` is a port of `bot/rules.py`
  plus the payment rule of `bot/payment.py`, reading the engine's input objects
  directly (no `toModel` unless profiling says it is cheap). Seeded.
- `sim/search.js`: `flat` (N playouts per candidate, common seeds, best mean)
  and `uct` (tree over action-menu moves of both players, rule policy for
  sub-choices and for playouts, UCB1, fixed playout budget per decision).
- `sim/arena.js`: mirrored pairs between two named players in-process, spread
  over worker threads; prints VP difference per game with a 95% interval in the
  same form as `tournament.py`.
- `sim/serve.js`: long-lived process, one JSON request per line on stdin
  (`{save, color, player, budget}`), one reply (`{body, stats}`). `tfmbot.py`
  gets `--chooser sim --sim-player NAME`: at each action menu it reads the
  current save (as `bot/sim.py` does today, so the game still needs
  `undoOption=true`), asks the server process, and submits the body. Other
  prompts are answered by the same process's rule policy.

Randomness: playouts take a seed for the policy; replicate k of every candidate
shares a seed. The engine's own rng comes with the save, so the deck order is
the real one (the "cheating" above).

Speed: target 100 rule playouts/s per core from generation 5 and 600/s on 8
threads. Measure first, then optimise the top of the profile; expected
suspects are `toModel`, re-parsing the save per clone, and log building.

## How it is judged

1. Replay check passes on the four recorded games (kept as a smoke).
2. JS `rule` beats JS `random` by about the 56 VP the Python one does, and
   picks the same move as the Python rule player at saved positions (smoke; any
   difference is listed and explained or fixed).
3. `flat` reproduces the server-path candidate means at saves 60, 89 and 121
   within their standard errors.
4. Arena: `flat` against `rule`, then `uct` against `flat` and `rule`, at least
   50 pairs each. These are the first results in this project with tight
   intervals.
5. On the real server: the best of them against `haiku-only`, about 12 pairs,
   a few dollars. Needs the user's word.

## Left to the builder

File layout inside `sim/`, worker-thread details, UCT constants (start with
c = 1.4 on margins scaled by 20 VP), smoke scripts in `/tmp/tfmbot/`, and the
wording of two `CLAUDE.md` bullets (the file is at 183 of 200 lines).

## Results (2026-12-17)

All search results below still see the save's deck order.

**Speed and fidelity.** Rule playouts run at 128 a second from generation 5
and 83 a second from generation 1 on one core, against about 1 a second on the
server path. Four recorded server games (55 to 147 moves) replay with every
move accepted and identical final scores. The profile is about 40% the
engine's menu building, 10% clone and 13% our resolver, so little cheap speed
is left.

**Memory leak, fixed.** The engine's `gotoEndGame` is async, so each finished
playout left a pending microtask holding its game (about 170 KB). One arena
worker ran out of heap. `sim/engine.js` now replaces it with a synchronous
version; heap stays at about 25 MB over 1,500 playouts.

**Arena, 50 mirrored pairs each.**

| A | B | VP per game (A − B) | 95% interval | Games | Seconds per game |
|---|---|---|---|---|---|
| `rule` | `random` (50 pairs) | +49.4 | 46.2 to 52.5 | — | 0.01 |
| `rule` | `rule` (200 pairs) | +0.4 | −1.0 to 1.8 | — | 0.01 |
| `flat:16` | `rule` | +37.0 | 33.0 to 41.0 | 97–2 | 122 |
| `flat:64` | `rule` | +44.7 | 40.4 to 48.9 | 98–2 | 840 (includes a laptop sleep) |

Search changes the rule player's pick in about 45% of decisions. Four times
the playouts buys about 8 VP.

**Real server, against `haiku-only`, 20 mirrored pairs, $2.02.**

| A | VP per game (A − Haiku) | 95% interval | Games |
|---|---|---|---|
| `sim-flat` (`flat:16`) | +1.9 | −2.4 to +6.3 | 22–18 |
| `rule` (earlier, 15 pairs) | −5.1 | −9.7 to −0.4 | 8–22 |

Search lifts the rule player by about 7 VP against Haiku, to level. The
+37 VP against `rule` does not carry over: playouts assume a rule-player
opponent. Results are in `tournaments/sim-flat-vs-haiku-only-v3/`; the
unsuffixed and `-v2` directories hold only failed launches (a rejected API
key, then a Brotli decoding error fixed in `bot/llm.py`).

**UCT tuning, 10 pairs each, `uct:256:c` against `flat:16`.** c = 0.3: +5.4
(−3.3 to 14.1); c = 0.7: +7.7 (−0.8 to 16.2); c = 1.4: +6.0 (−4.2 to 16.1).
c barely matters. The budgets were not equal: UCT used 256 playouts a
decision against about 128 for `flat:16`, so this is roughly a tie.
`uct:128` is the equal-budget comparison still to run.

## Fair search: reshuffled hidden cards (2026-12-18)

`fairflat:N` is flat search where each playout first pools the draw pile with
the opponent's hand, sorts, shuffles by the playout seed and deals back at the
same sizes, and reseeds the engine's generator (`determinize` in
`sim/search.js`). Playout k uses the same deal for every candidate. The
discard pile is treated as known, a small overstatement. UCT is left on the
old path: one tree across different deals needs per-deal legality handling.

Check (`/tmp/tfmbot/fair_smoke.js`, save 60): card multiset conserved, own
hand kept, and permuting the true hidden cards leaves every fair candidate's
margins identical while the old path's change.

| A | B | VP per game (A − B) | 95% interval | Games |
|---|---|---|---|---|
| `fairflat:16` | `rule` | +30.6 | 26.0 to 35.3 | 91–8, 1 tied |
| `fairflat:16` | `flat:16` | +2.9 | −0.1 to 5.9 | 54–40, 6 tied |

Seeing the deck order was worth little or nothing: head to head, the fair
version is level with the old one or slightly ahead.

## Later results (2026-12-18)

- `uct:128:0.7` against `flat:16`, 50 pairs, equal playout budgets: −1.5 VP per game
  (−4.6 to 1.5), 48–50. UCT ties flat search here.
- Server diagnostic, `sim-fairflat` against `rule`, 15 pairs: +25.5 (17.1 to 33.9), 27–3.
  Consistent with the arena's +30.6, so the bridge is sound.
