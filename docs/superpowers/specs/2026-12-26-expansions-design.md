# Corporate Era, Prelude and Colonies: design

2026-12-26. Approach picked by the user in conversation; this document awaits approval.

## Why

The base-game bot now gives the user's partner, whom it is built for, a hard time. The next step is
the game with Corporate Era, Prelude and Colonies.

## Goals, non-goals

- Goal: a bot that plays a full 2-player game with all three on, in `scripts/play-bot` and the arena.
- Goal: strong at it, by retraining on games of exactly this setup.
- Goal: base-game play stays identical.
- Non-goal: Venus, Turmoil, other maps, drafting, or tuning for one or two of the three alone.
- Anti-goal: using preludes, corporations or cards the player cannot see.
- Anti-goal: editing the game (`upstream/`), or spending API money.

Assumed, not confirmed by the user: all three always on together, Tharsis, no draft, no World
Government. This matters for training, not for the build.

## What was measured

Current bot in a throwaway copy with colony prompts answered at random, 660 full-setup games:

- 611 finished. All 49 failures are Stormcraft paying a heat cost with floaters.
- The learned player's games take about 1.6 times as long to simulate as base games (212 against 128 ms),
  and last to about generation 17 instead of 14.
- Existing weights load: new cards have no weight of their own but still count by cost, tags and production.

## Approaches

1. **All three at once, with weights of their own** (picked). Knowledge of base cards carries over and
   the base game cannot regress. Nothing new is playable until Colonies works.
2. One expansion at a time. Playable sooner, but three rounds of training, two of them partly wasted.
3. One set of weights for every setup. Suits mixing expansions; needs more data and risks the base game.

## Design

**Prompts (`sim/moves.js`).** Answer `colony` prompts. Split a heat cost between heat and floaters, heat
first. Trading becomes one candidate move per colony, so search can compare them; the fee is chosen by a
fixed rule (energy, then MC, then titanium) to keep the number of candidates down.

**Colony sense (`sim/policies.js`).** A rough MC value for each colony, from its track, printed benefits and
whose colonies sit on it, decides where to trade and build whenever there is no search. Trades that would
yield nothing are not offered as candidates.

**Opening (`sim/buy.js`).** Find the corporation, prelude and project groups by title, not position. The
search samples prelude pairs alongside corporations and cards, and values each prelude the same way.
Preludes that bring money are played first.

**Hidden information (`sim/buy.js`, `sim/search.js`).** Fair copies also reshuffle the prelude deck with the
opponent's dealt and unplayed preludes. Colony tiles are public and stay as they are.

**Inputs (`sim/features.js`).** Add: trade income now, bonus handed to the opponent, my and their colonies,
free trade fleets, and what a card gives in colonies, fleets and trade discounts. Weights are looked up by
name, so old files keep working.

**Weights.** The base game keeps `sim/policy-weights.json`. The full setup uses
`sim/policy-weights-expansions.json`, chosen from the game's own options, so nobody has to pass a file.
It starts as a copy of the base weights.

**Live play.** `sim/serve.js` accepts the base game or exactly these three together and refuses anything
else. `scripts/play-bot --expansions` creates the game. README and CLAUDE.md get a line each, and CLAUDE.md
stays under 200 lines.

**Training.** Self-play graded by search, as for the base game, then a refit that starts from the current
weights. One shard is timed first, and the length of the run is set from that.

## Order of work

1. Build everything above except training.
2. Checks 1 to 4 below. The user and their partner can then try it, untrained.
3. Pilot shard, self-play run, refit.
4. Check 5, then switch the full setup to the new weights if they win.

## Checks

1. Several hundred full-setup arena games: no unhandled prompts, no failed games, and failed playouts
   (which search silently drops) counted and close to none.
2. Base game: a same-seed arena run before and after gives identical games.
3. Hidden information: changing the opponent's hidden preludes and cards does not change a decision.
4. Live: bot against bot on the local server, with no error entries in the search log (the bot otherwise
   falls back silently to a weaker player).
5. Strength: the retrained bot against the untrained one, full playing strength, fresh deals. Keep the new
   weights only if the 95% interval is above zero.

## Left to the builder

The colony value formula, the exact new inputs, and how many playouts the larger opening search needs.
The unadopted experiments in the `awards` worktree (endgame rule, neural net, hand cap) stay out.
