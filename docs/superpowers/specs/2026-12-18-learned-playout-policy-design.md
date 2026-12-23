# Learned playout policy: design

2026-12-18. Follows `2026-12-17-inprocess-sim-design.md`.

## Why

Flat search beats the rule player by 30 VP in the arena but is only level with
Haiku on the server. Every playout assumes both seats continue like the rule
player. A playout policy that plays more like a searcher should make the
estimates better against any opponent, and it costs nothing to run.

## Goals

- A fast policy for action-menu moves, fitted to what flat search picks.
- Usable anywhere `rule` is: as an arena player and inside playouts.
- Playout speed within about 20% of the rule player's.

Non-goals: neural networks, GPU training, learning the non-menu prompts (card
buying, tile placement, payment stay with the rule player for now).

## Approaches

1. **Imitate the search (chosen).** Record search decisions in arena games,
   fit a model that scores each candidate, play the top score. Then search
   over the new policy and repeat. This is the classical loop (rollout policy
   improvement; "expert iteration" in later work).
2. **Tune the rule player's constants** (option order, city generation, buy
   limits) by arena hill-climbing. Simple, but it can only reach policies the
   rule player's fixed shape allows.
3. **Learn a position evaluation** and stop playouts early. Bigger speed gain,
   but it needs a good value signal first; it is the natural step after this.

## Design

**Data.** `sim/arena.js --record FILE` writes one JSON line per search
decision: the features of each candidate, each candidate's mean margin and
which one search picked. Source: `fairflat:16` against itself, a few hundred
games (about 70 decisions a game).

**Features, per candidate.**
- Move kind: play card, each standard project, convert plants, convert heat,
  blue-card action, claim milestone, fund award, pass.
- State: generation, megacredits, megacredit and other production, terraform
  rating, steps left on each global parameter, cards in hand, my lead in
  score.
- For a card: cost, victory points, whether it raises production, raises a
  global parameter, places a tile, or is an event.
- Kind crossed with generation band (early, middle, late), so the model can
  learn "production early, points late".

**Model.** Linear scores with a softmax over the candidates of one decision,
fitted by gradient descent to the search's pick, weighted by how far the pick
beat the rule player's own choice. Weights live in a JSON file in `sim/`.
Training is a short Python script; the policy itself is JavaScript.

**Player.** `learned` (optionally `learned:FILE`), and `fairflat:N` gains an
option naming the playout policy.

## How it is judged

1. Held-out agreement with the search's pick, against the rule player's
   agreement (about 50%).
2. Arena: `learned` against `rule`, 50 pairs. It should win clearly.
3. Arena: `fairflat:16` with learned playouts against `fairflat:16` with rule
   playouts, 50 pairs.
4. If 3 is positive: a second round (record from the new searcher, refit),
   then a paid match against `haiku-only`, with the user's word.

## Left to the builder

Exact feature list and encoding, learning rate and regularisation, the number
of recorded games, smoke scripts in `/tmp/tfmbot/`.

## Results (2026-12-18)

Round 1: 100 mirrored pairs of `fairflat:16` self-play gave 23,793 recorded decisions
(`sim-results/decisions-r1.jsonl`). Weights fitted with `--tau 4 --no-rule`.

| A | B | VP per game (A − B) | 95% interval | Games |
|---|---|---|---|---|
| `learned` | `rule` (100 pairs) | +20.0 | 17.4 to 22.6 | 168–31 |
| `fairflat:16:1:learned` | `fairflat:16` (50 pairs) | −1.8 | −5.5 to 1.9 | 44–55 |

- The learned policy alone is much stronger than the rule player, with no search.
- Using it inside playouts did not make the search stronger at equal playout counts,
  and its playouts are about 40% slower (29 against 47 a second from generation 1).
- The offline measures (agreement with the search, margin given up) showed no gain over
  the rule player on held-out decisions, yet play showed +20. The per-decision playout
  means are too noisy for those measures; judge weights by arena play, which takes seconds.
- Tau by play against the rule player (17,000 decisions, 100 pairs): 0.5 → +6.2,
  1 → +12.8, 2 → +17.4, 4 → +18.3, 8 → +15.1.
- A rule-pick feature (`fit_policy.py` adds it unless `--no-rule`) did not help offline
  and is not read by the player.
