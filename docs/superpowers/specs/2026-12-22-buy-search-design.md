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
