# Corporate Era, Prelude and Colonies: build plan

**Goal:** the bot plays, and is trained for, the 2-player game with all three expansions on.

**Spec:** `docs/superpowers/specs/2026-12-26-expansions-design.md` (approved 2026-12-26). Built in one
session on branch `expansions`, from the released `3017142`.

## Constraints

- `upstream/` is never edited. No test files in the repo: smoke scripts live in `/tmp/tfmbot/`.
- Same-seed base-game results are identical before and after every task.
- No API spend, no push. `CLAUDE.md` stays under 200 lines.

## Tasks

- [x] **1. Prompts and colony values.** New `sim/colonies.js`: `tradeValue(game, player, name)`,
  `buildValue(...)`, `choose(title, names, ctx)`, `vpPerResource(card)`. `sim/moves.js`: `h_colony`, the
  Stormcraft heat split, the trade fee order (floater, energy, MC, titanium), one candidate per colony with
  a trade worth something. `sim/policies.js`: rule and learned players trade, build and order preludes.
  *Check:* 600 full-setup games by `rule` and `learned`, none failed.
- [x] **2. Opening and hidden cards.** `sim/buy.js` finds groups by title, searches prelude pairs, and
  reshuffles preludes in `fairCopy`; `sim/search.js` does the same in `determinize`.
  *Check:* `plan+buyall` games with failed playouts near zero; swapping the opponent's hidden preludes
  leaves the opening choice unchanged.
- [x] **3. Inputs, weights, arena.** `sim/features.js` inputs; `loadWeights(file, game)` picks
  `sim/policy-weights-expansions.json` when expansions are on; `sim/arena.js --setup full`.
  *Check:* base-game results identical; old weights files still load.
- [x] **4. Live play.** `sim/serve.js` accepts base or exactly all three; `scripts/play-bot --expansions`;
  README and CLAUDE.md. *Check:* bot against bot on the local server to the end, no search errors.
- [x] **5. Training.** Time one shard, run self-play, refit from the current weights, full match against the
  untrained bot on fresh deals; adopt only if the interval is above zero.
  *Result (2026-12-27):* two rounds of self-play, 850 games, fitted together from the base-game weights.
  Full strength on 31 fresh deals: +8.1 points a game (95% interval 3.6 to 12.6), 40 won, 21 lost, 1 tied.

## Review focus

- Trading with nothing to pay with, or only colonies that yield nothing: no trade offered, no crash.
- Titan, Enceladus and Miranda before anyone can hold their resource: inactive, never picked.
- A prelude that can't be paid for: the engine discards it, the bot carries on.
- A second colony on the same tile and tiles added mid-game by Aridor.
- An opponent who has already picked an opening hand: their real choice never reaches a playout.
