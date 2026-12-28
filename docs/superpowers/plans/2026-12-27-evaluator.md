# Position evaluator: build plan

> **For agentic workers:** use superpowers:executing-plans, task by task. Steps use checkboxes.

**Goal:** a stronger bot for the same thinking time, by stopping simulated games a few generations ahead
and letting a small trained network estimate the final margin.

**Setup:** 2 players, Corporate Era + Prelude + Colonies, no draft, Tharsis. The base game is left alone.

## Evidence (2026-12-27, throwaway code in `sim-results/value/`)

154 decisions spread over whole games, top five moves each, scored by 128 separate full playouts per move,
with the bot's own rule (keep the trained player's move unless another leads by 2 standard errors).

| Method | Time | Gain per decision over the trained player's move |
|---|---|---|
| 16 full playouts (today) | 100% | +0.72 VP |
| 16 playouts, stop after 4 generations | 45% | +0.83 (difference +0.11 ± 0.15) |
| 35 playouts, stop after 4 generations | 99% | +1.06 (difference +0.34 ± 0.21) |

- So: the same quality in about half the time, or roughly half as much gain again in the same time.
- 3 and 4 generations do equally well; 2 is worse late in the game. With under 20 steps left the gain is
  small (+0.13 ± 0.15), because whole games are short by then.
- One playout alone is as accurate as the network. It helps only because its error is mostly shared by the
  moves being compared, so it must not replace playouts altogether.
- "Gain" is judged by playouts of the trained player, not by strong opponents. Only a match settles it.

## Constraints

- `upstream/` is never edited. No test files in the repo: checks are scripts in `sim-results/tools/`.
- With early stopping off, same-seed games are identical to today's (`fast/bench.js` fingerprints).
- No API spend; no push without the user's agreement. `CLAUDE.md` stays under 200 lines (now 199).
- The evaluator belongs to one set of player weights: refit it whenever those change.

## Tasks

- [x] **1. Evaluator.** New `sim/value.js`: `inputs(game, player) -> number[]` (both players' resources,
  production, tags, cards, colonies; points difference, steps left, generation) and
  `estimate(net, game, player) -> margin`. New `sim/fit_value.py` writes
  `sim/value-expansions.json`, stamped with a hash of the player weights it was fitted to.
  About 10,000 fast self-play games; the trial took a few minutes to play and 12 s to fit.
  *Check:* estimates match Python to 1e-6 on 100 positions; a hash mismatch turns early stopping off with
  a warning, never a wrong estimate.
- [x] **2. Early stopping.** `playout(..., stop)` in `sim/search.js` ends at the first action menu `stop`
  generations on and returns the estimate, or the true margin if the game ends first. Player name
  `plan:35~4:2` (35 playouts, 4 generations); plain `plan:16:2` is unchanged.
  *Check:* fingerprints unchanged without `~`; failed playouts stay at zero; whole-decision time within 10%
  of `plan:16:2`, measured including loading.
- [x] **3. Better inputs, one round only.** (Result: no gain, not kept.) Add what the bot holds in hand (count and value by the player
  weights, for its own side only) and colony tracks. *Keep only if* the decision test above improves on
  fresh seeds.
- [x] **4. Match.** (Result, with 32 playouts: +5.8 ± 3.0 VP over 60 deals, 74 games to 44. Adopted.) `plan:35~4:2+buyall` against `plan:16:2+buyall`, full strength, fresh deals, 60 deals.
  *Adopt only if* the 95% interval is above zero. If not, stop here and tell the user.
- [x] **5. Card buying.** (Result: `+buyall:160~4` beat `+buyall` by 3.7 ± 2.9 VP over 60 deals, 74 games to 44. Adopted.) The same early stop in `sim/buy.js`, after the 64-against-32 purchase match
  has reported. Decision test first, then a match under the same rule.
- [x] **6. Training.** (Result: 1,000 graded games; the best of 14 fits beat the current weights by only 0.6 VP (0.2 to 0.9) over 6,000 quick deals, too little for a full match to confirm. Weights unchanged.) Use early stopping to grade self-play, giving about twice the graded decisions per hour,
  then another round of training. Refit the evaluator to the new weights and repeat task 4.

Later, and only if 4 succeeds: planning two actions together; aiming to win rather than for margin late on.

## Review focus

- The game ends before the stopping point: use the true score, not an estimate.
- The first menu after the stop belongs to the opponent: flip the sign.
- An opponent's hidden hand must not reach the evaluator: only its size is used.
- An older weights file without an evaluator, and the base game: play whole games as today.
- Close endgames: an estimate must never hide a move that ends the game while ahead.
