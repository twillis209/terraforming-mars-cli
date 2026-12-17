# Rule+search: rollouts over the rule player (short design)

Date: 2026-12-10. Builds on `2026-12-09-playout-search-design.md`; branch `playout-search`.

## Why

Gate 2 of the playout search failed because the playout stand-in (the rule
player) does not play like the mover it stood in for (Haiku): it missed the
model's follow-up moves and ran games long. If the mover *is* the rule player,
that mismatch goes away. This is the classic rollout algorithm (Tesauro and
Galperin, 1996): one step of look-ahead on top of a fixed policy. It makes no
API calls, so it can be measured with as many games as we have patience for.

## Goals, non-goals

- Goal: find out whether rule+search beats plain rule, and by how much.
- Goal: keep the LLM search path (`--chooser llm --search`) working unchanged.
- Non-goal: fair play. Playouts still see the real deck and the opponent's hand.
- Non-goal: searching sub-choices (tile placement, card targets, card buying).
- Anti-goal: any paid run before the free comparison shows a clear win.

## Approaches

1. **All candidates, best mean** (chosen). Every legal menu move is played
   out; the highest mean margin is submitted. The plain classic recipe.
2. **All candidates, override rule against the rule player's own pick.**
   Safer against noise, but mostly reproduces plain rule. Kept as a switch,
   because comparing the two is free.
3. **Model ranks, playouts decide** (existing). Not usable here: the rule
   player cannot rank, and the stand-in mismatch is what failed.

## Design

- `SearchChooser(inner, playouts, from_gen, k, min_gap, propose, select)`:
  - `propose="rank"` (default): today's behaviour.
  - `propose="all"`: no ranking question. The inner chooser answers the menu
    normally; the candidate that answer corresponds to goes first. Every other
    candidate from `candidates()` follows in menu order, each built with
    `forced_response`. Candidates that cannot be built are skipped and logged.
    `max_candidates` (0 = no cap) truncates the list after the first.
  - `select="override"` (default): today's rule. `select="best"`: the highest
    mean among candidates with at least one finished playout; ties go to the
    earlier candidate, so the inner chooser's pick wins a tie.
- Playouts are unchanged: plain rule players on both seats, epsilon 0.15,
  common random numbers, from generation 4.
- Log row: same shape as today (a `rank` row carrying the `search` record),
  with model `search`, cost 0, and two new fields, `propose` and `select`.
- `tfmbot.py`: `--search-propose {rank,all}`, `--search-select
  {override,best}`, `--max-candidates N`. With `--chooser rule --search`,
  propose defaults to `all` and select to `best`; with the LLM chooser the
  defaults stay `rank` and `override`.
- `tournament-configs.json`: `rule-search` (`--chooser rule --search`) and
  `rule-search-override` (adds `--search-select override`).

## How it is judged

1. Timing: one `rule-search` vs `rule` game. Sets `--playouts` and
   `--max-candidates` so a game takes well under an hour.
2. `rule-search` vs `rule`, about 20 mirrored pairs (games need
   `--set undoOption=true`). Free.
3. Only if 2 is a clear win: `rule-search` vs `haiku-only` (a few dollars).

## Caveats

- Against plain rule the playouts model the opponent exactly and see hidden
  cards, so the result is an upper bound on a fair version.
- The ceiling is the rule player's blind spots: search only finds moves whose
  payoff the rule player can then realise in the playout.

## Left to the builder

Exact log wording, flag help text, and smoke scripts (in `/tmp/tfmbot/`).

## Results

### Timing (1 deal, 2 games, 16 playouts, epsilon 0.15, 2026-12-11)

- rule-search vs rule: 80–76 and 85–85, so +2.0 VP a game (no interval from one pair).
- About 48 searched decisions a game, median 6 candidates (max 17), 13–15 min of
  search a game when the Mac is awake.
- Best-mean changed the rule player's own pick in 56–75% of decisions: too often to
  be signal at a per-candidate SE of about 2.5 VP.

### Noise (free checks at saves of the timing game, 16 playouts)

- Epsilon 0 against 0.15, per-candidate SE: generations 5 and 7 unchanged
  (about 2.0 and 1.5 VP); generation 9 falls from 1.2 to 0.5, generation 10 to 0.
  Early noise comes from the rule players' random card buys, not from epsilon.
  Added `--playout-epsilon` (default 0 for rule, 0.15 for LLM).
- Paired differences under common seeds (epsilon 0): SE 1.0–2.0 VP at generations
  5–7, 0.4 at generation 9. Real gaps between candidates reach 6–8 VP, so there is
  signal, but picking the best of many candidates early still rides on noise.
- Identical results for different first moves (e.g. Greenery then the GHG action,
  against the GHG action then Greenery) are transpositions: the rule player's next
  action in the same turn is the other move. Not a bug.
