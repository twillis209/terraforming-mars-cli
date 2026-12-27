# Buying search: design

2026-12-22. Follows `2026-12-18-learned-playout-policy-design.md`. Approved by the user in conversation.

## Why

The AI is meant to beat strong human players at the 2-player base game. Every
non-LLM player still buys project cards at random and picks its corporation at
random, because search runs only at the action menu.

Throwaway experiment (`/tmp/tfmbot/buyspike.js`): `learned` in both seats, only
side A's buying differs, mirrored pairs.

| A's buying, against random buys | VP per game | 95% interval | Pairs |
|---|---|---|---|
| nothing | -15.4 | -17.8 to -12.9 | 100 |
| every card offered | -2.9 | -4.9 to -0.9 | 100 |
| search, research buys | +15.6 | 10.5 to 20.8 | 12 |
| search, research buys, corporation and opening hand | +27.0 | 19.7 to 34.2 | 12 |

## Goals, non-goals

- Goal: choose research buys, corporation and opening hand by fair playouts.
- Goal: the same code in the arena and in `tfmbot.py` on a real server.
- Goal: switchable, so each part is measured on its own.
- Non-goal: tile placement, card draws from actions, drafting, expansions.
- Anti-goal: using any card the player cannot see.
- Anti-goal: a paid match without the user's word.

## Approaches

1. **Search every buy with playouts** (picked). Shown to work, no API cost, a few
   seconds a buy.
2. **Learn card values from those searches.** Near instant and usable inside
   playouts, but needs 1's data. The natural follow-up.
3. **Let an LLM choose.** Costs money per game, too slow for playouts.

## Design

- `sim/buy.js`. Research: every affordable subset of the offer gets the same playout
  seeds; a ridge fit of margin on card indicators gives each card's value; buy the
  cards with positive value. Opening: random (corporation, hand) samples, the same
  fit plus a corporation term and a hand-size-squared term; best predicted pair.
- Copying at a buy prompt: the engine redraws the offer when a save in the research
  phase is loaded. Draws come from the front of the draw pile, four per player in
  seat order, so the copy's pile starts with my offer and four random hidden cards
  for the opponent. An opponent who has already bought is offered cards again in the
  copy and buys none.
- Fairness: draw pile, opponent's hand, and the opponent's offer or dealt cards are
  pooled, sorted and shuffled by the playout seed.
- Player names: suffix `+buy` (research) or `+buyall` (also the opening), for example
  `learned+buyall`, `fairflat:16+buyall`.
- Bridge: `tfmbot.py` sends the save plus the offer from its own prompt. The opponent's
  offer is not in the save, so those cards stay out of the pool; the bot must not
  learn which they are.
- Any failure falls back to the rule player's answer and is logged.

## How it is judged

1. The copy shows exactly the real offer, in both seats, whether or not the opponent
   has already bought. Permuting the hidden cards changes nothing.
2. Arena, 50 pairs each: `learned+buyall` against `learned`, `fairflat:16+buyall`
   against `fairflat:16`, and `+buyall` against `+buy`.
3. Free server match against `rule`, no errors in the log.
4. If 2 holds: 15 pairs against `haiku-only`, about $1.50, with the user's word.

## Left to the builder

Playout counts, ridge strength, the step-limit failures (about 1% of playouts).

## Results (2026-12-23)

VP per game with 95% intervals; mirrored pairs on fresh deals.

| Comparison | Pairs | Result |
|---|---|---|
| `learned+buyall` vs `learned` | 50 | +28.0 (24.1 to 31.8) |
| `learned+buyall` vs Haiku (bot before the fixes below) | 15 | +15.2 (9.3 to 21.2), 24/30 |
| Refit round 1 vs earlier weights, both `+buyall` | 40 | +8.8 (5.1 to 12.6) |
| Refit round 2 vs round 1, both `+buyall` | 100 | +0.5 (-1.5 to 2.5), not adopted |
| `plan:16:2+buyall` vs `learned+buyall` | 30 | +14.8 (11.3 to 18.3), 47/60 |
| `plan:32:2+buyall` vs `learned+buyall` | 14 | +15.6 (10.8 to 20.4) |
| `plan:16:2+buyall` vs Haiku, real server | 40 | +25.8 (21.9 to 29.7), 73/80 |
| Refit round 3 vs round 1, both `plan:16:2+buyall` (2026-12-25) | 48 | +7.1 (3.8 to 10.4), 63-31-2, adopted |

- **Correction.** Until commit 3422989 a `learned=FILE+buyall` player judged its buys with the
  installed weights, not its own. Comparisons of weights with buying before that are mismatched:
  round 1 looked like +17.4 and round 2 like -3.8. The rows above are matched reruns.
- Round 2 gains +4.5 (3.4 to 5.7) without buying search but nothing with it, so weights must be
  compared in the configuration that will play.
- Round 3 was fitted (tau 8, l2 1e-4) to 54,690 decisions from 1,000 games of `teach:6:35` self-play between
  round 1 weights and a variant that rushes the global parameters, with the race inputs (milestones, awards,
  corporations, ending the game) and `free` (no passing while a free move is left). The race inputs add
  little on held-out decisions (2.55 VP given up against 2.59 without, 2.64 for round 1). On 61 positions
  from five human games, its forecast bias falls from +14.8 to +10.0 VP (generations 9-13: +17.7 to +8.1).
- Milestones are claimed as soon as they can be (`claim`, 2026-12-26), without a search. People watching the bot
  saw it sit on Mayor and Gardener; its simulated opponents rarely race, so its playouts see no hurry. Without
  search, 700 pairs: +0.7 (-0.3 to 1.7) against waiting, and no difference against the racing variant.
- `plan` needs its evidence threshold. In a 14-pair screen, Z = 0, 1, 2 gave -2.3, +8.0, +10.6:
  taking the best noisy mean undoes the benefit of searching.

### Where it still loses to Haiku

In the 73 wins the bot's lead comes from cities (+18.2), awards (+10.6), card points (+7.1) and
milestones (+4.9); it trails by 12.1 terraform rating. In the 7 losses it trails by 23.3 and the city
and award leads shrink. It also ends with 7.7 unplayed cards on average. Haiku rarely
contests cities or awards; a strong human will, so this margin should not be read as strength
against people. Self-play has no opponent that races the global parameters.
