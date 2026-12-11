# Playout search: the LLM proposes, simulation decides

Date: 2026-12-09. Status: design, awaiting approval.

## Why

This is a hobby project. Prompt-level changes have stopped paying: three
experiments (economy prompt, playability aid, awards-and-cities aid) gave no
gain, and one made Sonnet worse. The owner wants to try search instead, partly
out of interest in how classic game AI worked, and chose a hybrid: a language
model narrows the choices and simulation picks among them (the AlphaGo recipe
in miniature).

### Evidence so far (2026-12-07 to 12-09)

- `sonnet-awards-cities` vs `sonnet`, 15 pairs, $18.29: −5.1 VP/game for the
  aids, 95% interval −9.9 to −0.3. Logs: with the aid Sonnet funded 57 awards
  for 774 MC against 33 for 486 MC, for the same net award VP; it funded on
  ties and thin early leads (won 61% vs 76%). The cities aid looked neutral.
- `sonnet` vs `haiku-only`, 15 pairs, $9.47: −3.5 VP/game for Sonnet, interval
  −10.4 to +3.4; games 15–15. Sonnet costs about seven times as much per seat
  and is not detectably stronger. Sonnet buys 9.6 cards a game, Haiku 20.6.
- Log mining (38 plain-Sonnet seats, 116 plain-Haiku seats): Sonnet ends with
  MC production under 8, buys about 11 standard projects a game, and leaves
  about 24 MC plus steel and titanium unspent.
- Spike (throwaway scripts in `/tmp/tfmbot/`: `spike_search.py`, `rulebot.py`):
  - A mid-game position can be copied: insert a save row of a game into the
    server's SQLite `games` table as save 0 of a fresh game id, then create a
    game with `clonedGamedId` set to that id. The server deserialises it.
  - A playout to game end over HTTP takes about 1 s; 240 playouts in 33 s with
    8 worker processes.
  - Random playout players give no signal: five first moves at generation 6
    all scored −29 to −32 with standard deviation about 18.
  - A simple rule-based player does: standard deviation about 5 at generation
    6, "pass" 6 VP worse and "fund an award" 13 VP worse than sensible moves,
    ±0.6 to 0.9 with 48 playouts each. At generation 9 a useless card play was
    9 VP worse than passing (checked: real). At generation 3 the options were
    not separated (standard deviation 10–12).

## Goals

1. A seat option, `tfmbot.py --search`, that at each top-level action menu has
   the model name up to three candidate actions, plays each out many times on
   copies of the game, and submits the one with the best average final VP
   margin.
2. A rule-based player, usable as the playout policy and as a free opponent
   (`--chooser rule`).
3. A measurement: the same bot with and without search, in `tournament.py`,
   on Haiku.

## Non-goals (later, if this works)

- Honest search. Version 1 cheats: a copied game holds the real deck order
  and the opponent's hand, and playouts use them. The owner agreed to start
  this way and make it honest afterwards (reshuffle the unknown cards in the
  copied state before each playout).
- Searching anything but the top-level action menu: card buying, drafts,
  corporation choice and tile placement stay with the model.
- Deeper search (more than the first move), short playouts scored by a
  formula, or running the game engine in-process instead of over HTTP.

## Anti-goals

- A search seat that hangs or crashes a tournament. Any search failure
  (snapshot, clone, playout, timeout) falls back to the model's first choice
  and is logged.
- Playouts filling the disk or the main database. They run on a separate
  playout server whose database is throwaway and in memory (see below).
- Use against anything but the local server. Search needs the server's SQLite
  file; `--search` refuses to run unless `base_url` is localhost.
- Overriding the model on noise. Search replaces the model's choice only on
  a clear gap (see the override rule).

## Constraints

- Repo rule: no automated test files. Verify with smoke scripts in
  `/tmp/tfmbot/` against the local server.
- `tfm._PLAYER_ID` is a module global, so one process drives one seat at a
  time. Parallel playouts need separate processes. `multiprocessing.Pool`
  hung in the spike; plain worker subprocesses worked.
- The server creates at most one game per millisecond (HTTP 429 otherwise);
  clone creation retries.
- The server saves a game at a player's first action of a turn, and before
  every action only when the game option `undoOption` is on
  (`upstream/src/server/Player.ts`, `takeAction`). With it on, the action menu
  gains an Undo option after the first action of a turn.
- The server writes the whole game state (about 46 KB) to its database at
  every save, about 60 saves a playout: nearly 3 MB a playout. The spike grew
  the main database by about 2 GB. A tournament is on the order of 100,000
  playouts, so playouts must not write to the main database or to disk.
- The server finds its database at `./db/game.db` relative to its working
  directory, and its port from `PORT`.

## Approaches considered

- A. The model proposes, playouts decide. Chosen: the model cannot over-act
  on a number it is shown, and search off is a clean baseline.
- B. Playouts score every option and the model sees the scores. Rejected: the
  aids experiments showed the model misusing facts it is handed.
- C. The model plays the playouts. Rejected: about $0.04 and minutes per
  playout, dozens needed per decision.

## Design

### `bot/rules.py` — rule-based player

`RuleChooser(seed)` implements the chooser protocol (`choose(q)`, plus
`observe(player)` for generation and colour). Port the spike's `rulebot.py`:
claim a milestone, convert plants, convert heat, play the most expensive
playable card, use a card action, buy a terraforming standard project
(Greenery, Aquifer, Asteroid; City from generation 8), else pass. It buys one
or two random cards a generation until generation 9, five at the start, never
funds awards and never sells patents. Tile spaces are scored from the label
(adjacent greeneries for a city, own adjacent cities for a greenery, placement
bonus). Unknown prompts get a random legal answer. `tfmbot.py --chooser rule`
selects it.

### `bot/sim.py` — copy and play out

- Playout server: a second instance of the same server build, on its own
  port (8081), started from a scratch working directory on a RAM disk so its
  `db/game.db` never touches the SSD. It is used only for playouts and can
  be wiped and restarted at any time. Starting, stopping and wiping it is a
  documented command (and a launchd agent if it needs to stay up for a
  tournament). If the server needs files from its build directory relative
  to the working directory, link them in.
- `snapshot(game_id) -> snap_id`: read the game's latest save row from the
  main database (read-only) and insert it into the playout server's database
  as save 0 of a fresh game id, with `undoOption` turned off in the copied
  options so playouts save less. Before using it, check the save is current:
  the saved state must match the live view (same generation, active player
  and game age). If not, raise.
- `playout(snap_id, mover_color, first_response, seed) -> margin`: clone the
  snapshot, submit `first_response` as the mover, then let two `RuleChooser`s
  finish the game. Return the mover's final VP minus the opponent's. A
  rejected first response, a stuck game or a step limit returns no result.
- `evaluate(snap_id, mover_color, responses, n, workers) -> [(mean, se, count)]`:
  run `n` playouts per response across worker subprocesses, with a wall-clock
  limit per decision.
- `cleanup(ids)`: delete the snapshot and playout games from the playout
  server's tables (`games`, `participants`, `game_results`,
  `completed_game`), so the RAM disk does not fill.

The main database path is `upstream/db/game.db` in the repo; nothing in
`bot/sim.py` writes to it.

### `bot/search.py` — the search chooser

Applies only at the top-level action menu ("Take your first action" / "Take
your next action"), from generation 4 on (`--search-from-gen`, default 4: the
spike could not separate moves earlier, and early playouts are the slowest),
when the snapshot is current and there are at least two candidates. Everything else goes to the wrapped model chooser unchanged.

1. Expand the menu into candidate actions, one label each: every playable
   card, every available standard project, every other menu option (convert,
   claim, fund, card action, pass or end turn). Sell patents and Undo are not
   candidates.
2. One strong-tier model call ranks up to K = 3 candidates, best first, with a
   reason.
3. For each candidate, build the complete server response: the candidate
   fixes the first one or two choices; any further questions (which award,
   which space, a card's own prompts) are answered by the model as usual;
   payment stays in code.
   Prompts that appear only after the server accepts the move (a City
   standard project's tile, a card's later target choice) are not part of
   the response. In playouts the rule player answers them; in the real game
   the model does, as now. So a placement-dependent candidate is judged on
   the rule player's placement. (Builder's call: cheapest option; replaying
   model answers into playouts is a later refinement if the override log
   shows it matters.)
4. `evaluate` the K responses with N playouts each (default N = 16).
5. Override rule: submit the model's first choice unless another candidate's
   mean beats it by at least two standard errors of the difference between
   the two means; then submit the best such candidate. Picking the best of
   three noisy means at one standard error would override on noise about a
   third of the time.
6. Log candidates, means, standard errors, counts, the model's order, the
   pick, whether search overrode the model, and seconds spent.

`tfmbot.py --search` wraps the configured chooser; `--playouts N` sets N.
`--playouts 0` asks the model the same ranking question and submits its
first choice without simulating: the fair baseline for search.
The resolver hides the Undo option from every chooser.

### Game setup

Games with a search seat are created with `undoOption=true`, so every action
menu has a current save. `tournament.py` gets a way to pass create options
for a run (both seats share the game, so the baseline plays under the same
option).

### Measurement

In order; each step gates the next.

1. Calibration (free). For saved positions from finished tournament games
   (about 390 games in the main database), run playouts with no forced move
   and compare the predicted final margin with the real one. Sample positions
   across generations 4 to 10. Report the correlation and the mean error by
   generation. Gate: if the prediction does not track the real result
   (correlation under about 0.5 from generation 6 on), improve the rule
   player before going further.
2. Curiosity, not a gate: `rule` vs `random` (free) and `rule` vs
   `haiku-only` (about $1 for 15 pairs).
3. Override audit (cents). Run the search decision on about 50 saved
   positions without submitting, and read what it overrides and why. Gate:
   if the overrides are systematic nonsense, fix the cause first.
4. Tournament: `haiku-search` vs `haiku-rank` (the same bot with
   `--playouts 0`), 15 pairs. Model cost is close to the baseline's; the
   cost is time, probably several hours. Low `--parallel` (2), because all
   playouts share the playout server.
   - Interval spans 0 with a positive mean: extend to 30 pairs.
   - Negative mean: stop and read the override log before spending more.
5. Report the usual interval, how often search overrode the model, and the
   mean margin it claimed to gain.

## Left to the builder

- How candidates are forced through `resolve` (a forcing wrapper as in the
  spike, or a direct response builder).
- Worker process layout and the per-decision time limit.
- The exact currency check for a snapshot.
- How the RAM disk and playout server are set up and torn down on this Mac,
  and how `tfm.py` calls are pointed at the playout server inside playouts.
- Whether finished playout games also need evicting from the playout
  server's memory; measure its memory over about 1,000 playouts in a smoke
  and say what was found. Restarting it between decisions or games is an
  acceptable answer.
- Defaults for K and N if timing shows the estimate is off.

## Risks

- The playout player's blind spots become the search's. It never funds
  awards, so funding always looks bad; it values cards by price. Watch the
  override log for systematic nonsense.
- Early-game decisions may be unresolvable at N = 16. The one-standard-error
  rule then leaves the model's choice in place, so the cost is time, not
  strength.
- Cheating inflates the result against what an honest version would get.
- Tournament wall time may be several hours.

## Results

### Calibration (2026-12-10)

`.venv/bin/python -m bot.calibrate --games 60 --per-game 4` (seed 0): 60 of
the 180 finished two-seat tournament games, 4 action-menu saves each spread
over generations 4–10, 16 unforced rule playouts per save. Predicted: mean
playout margin for the saved active player. Actual: that seat's final VP
minus the opponent's. Error = predicted − actual. 240 positions, none
skipped, 571 s.

```
gens      n       r  mean err     MAE  mean pred  mean act
4-5      57    0.60      +1.9    10.1       +1.2      -0.7
6-7      74    0.69      -0.2     8.4       -1.0      -0.8
8-10    109    0.86      +0.5     6.4       +1.9      +1.4
6-10    183    0.80      +0.2     7.2       +0.7      +0.5
all     240    0.75      +0.6     7.9       +0.8      +0.2
```

For scale, the TR difference at the same saves correlates with the actual
margin at 0.41 / 0.34 / 0.26 (bands 4–5 / 6–7 / 8–10), 0.29 from generation
6 on. Positions from one game share their actual margin, so the effective
sample is nearer 60 games than 240 positions. One large late miss checked by
hand (generation 10, predicted +4, actual −6) was the real opponent funding
two awards after the save, which rule players never do.

### Override audit (2026-12-10)

`.venv/bin/python -m bot.audit --positions 50 --max-cost 1` (seed 0): one
random action-menu save (generations 4–10) from each of 50 finished two-seat
tournament games, cloned on the playout server; `SearchChooser.decide` with
Haiku ranking and 16 playouts per candidate, nothing submitted. Every
position was a "Take your first action" menu; "next action" menus were not
sampled. The model ranked 2.2 candidates on average; no candidate failed
to build in either run; no search errors. Run 1: 453 s, $0.032; replicate:
432 s, $0.029. The audit's path differs from a live seat: the snapshot is
taken from a clone in the playout database (not the main one), only
first-action menus were sampled, and playout seeds are unseeded, so
`--seed` fixes the positions only.

Run 1 (headline): 4 overrides out of 50 (8%), mean claimed gain +6.2 VP,
median gap 4.9 SE. A same-seed rerun (same 50 positions; the model's first
choice matched in only 39) gave 6 out of 48 (12%), mean +3.3 VP; only two
override positions recurred. By band, run 1: 2/34 at generations 4–8 and
2/16 at 9–10; run 2: 2/33 and 4/15. Each position built 1.2 alternatives
on average; at about 2.5% per alternative (one-sided 2 SE), chance alone
predicts about 1 override at generations 4–8 and 0.4 at 9–10 per run. In
run 2 the model ranked a single candidate at 2 positions, so nothing was
evaluated there.

Classification by distinct position: the 10 overrides fall on 8 positions
(Lichen over Mining Expedition overrode in both runs; Lava Flows was
overridden in both runs, by Trees and then by Import of Advanced GHG). Of
the 8:

| plausible | deterministic playouts (game-length artefacts) | marginal sampling gap | rule-player blind spot |
|---|---|---|---|
| 1 | 5 (2 replay-checked) | 2 | 0 |

These labels are judgments. Only two of the deterministic-playout
overrides were replayed to see why the lines differed; the other three
rest on SE alone. SE 0 means nothing in the playouts was random, not that
the difference carries no signal; for example, Pass over a Greenery
standard project with all parameters maxed is not obviously wrong. What the
evidence supports is that the 2-SE rule is unreliable when playouts are
near-deterministic, not that these overrides are wrong. The replays and
checks are in `/tmp/tfmbot/diag/` (untracked).

- Deterministic playouts: from generation 9 the rule player buys no cards, so the 16
  playouts of a move are nearly or exactly identical (SE 0.0–0.3 at 13 of
  16 positions in generations 9–10). Any butterfly difference, typically
  one line ending a generation earlier or later, then passes the 2-SE test.
  Example: generation 9, Helion, 12 MC: Adapted Lichen (+1 plant production)
  over the model's Mining Expedition (+1 TR, 2 steel, −2 opponent plants),
  +4.2 VP at 6.7 SE. Replaying it, Lichen's line ended at generation 11 in
  two of three playouts and Mining Expedition's at 12; the deterministic
  playouts made it recur in run 2.
- Marginal sampling gap: a 2–3 SE gap that does not replicate. Example: generation
  4, Equatorial Magnetizer action vs Dust Seals. Run 1 had Dust Seals +5.4 VP
  better (1.6 SE, no override); run 2 had the Magnetizer +6.5 VP better
  (2.6 SE, override). With 32 playouts each, the two candidates came out
  equal, while the same move evaluated in both slots differed by 3.3–3.5 VP.
  That same-move gap leaves a possible slot bias in `evaluate` unresolved,
  so this and the Lava Flows position are sampling noise or slot bias.
- Plausible: generation 5, 15 MC: Industrial Microbes (+1 energy and +1
  steel production, 12 MC) over the model's Asteroid standard project
  (14 MC, +1 TR), +8.8 VP at 3.0 SE. Production over an overpriced standard
  project at generation 5 is sound, though the claimed size is not.

No blind-spot overrides: awards were ranked first at 4 positions (3 in run
2) and never overridden, and the award line scored at least as well as the
alternatives each time, unlike the prediction under Risks (a forced award
is funded in the playout, and the rule-playing opponent never contests it).

Other findings:
- Playouts run long. At 17 audited positions, unforced rule playouts ended
  at generation 12.5 on average; the real games ended at 10.1. Hypothesis
  (not tested): production is overvalued against immediate TR. Five of the
  ten overrides (three positions) picked a production card over a TR move.
- The model ranks a plan, not alternatives. In 9 of 50 reasons (7 in run 2)
  the second candidate is a "follow-up" to the first. Search then compares
  the order of two moves the model meant to make both; in 5 of the 10
  overrides the model's first choice was still affordable after the pick.

Gate: of 8 distinct override positions, 1 is a plausible improvement, 5 are
deterministic-playout overrides judged to be game-length artefacts (2
replay-checked), 2 are marginal sampling gaps (possibly slot bias), and
none is a blind spot. The early band (generations 4–8, 2/34 and 2/33
against about 1 expected by chance) is close to chance. The late band's
overrides (2 and 4 against 0.4) are mostly deterministic playouts, where
the 2-SE rule is unreliable.

### Override audit, after fixes (2026-12-10)

Same audit after Task 8: an override now also needs a gap of at least
3 VP (`gap ≥ max(2·SE_diff, 3)`). Playout rule players take a random
top-level action 15% of the time, and `evaluate` uses common random numbers.
`.venv/bin/python -m bot.audit --positions 50 --max-cost 1 --seed 0
--exclude rule-vs-haiku-only --exclude rule-vs-random`, run twice. The
`--exclude` flag is new. The rule-player tournaments were added after the
first audit, and leaving their games out restores its game pool. Both runs
drew exactly the first audit's 50 positions. Run 1 took 543 s and cost
$0.033; the replicate took 536 s and cost $0.030. As in the first audit, a further 3
positions were skipped because search did not run (the model ranked a
single candidate), and these are not among the 50. Of the 50, 49 were
evaluated in each run. The exception is g97accb240bcc#65, where the
model ranked only Pass both times. There were no errors and no skipped
candidates, and every menu was "Take your first action".

| | first audit, run 1 | first audit, replicate | after fixes, run 1 | after fixes, replicate |
|---|---|---|---|---|
| overrides | 4/50 (8%) | 6/48 (12%) | 6/49 (12%) | 0/49 (0%) |
| gens 4–8 / 9–10 | 2/34, 2/16 | 2/33, 4/15 | 3/34, 3/15 | 0/34, 0/15 |
| mean claimed gain | +6.2 VP | +3.3 VP | +4.5 VP (median 3.4 SE) | n/a |
| positions with every SE < 1, gens 4–8 / 9–10 | 6/34, 15/16 | 5/33, 13/15 | 0/34, 6/15 | 0/34, 4/15 |

Overrides, run 1. All six had a candidate with SE below 1, so all six were
replayed with fresh seeds shared across candidates
(`/tmp/tfmbot/task9/`). Each candidate got 16 rule playouts, except
Pass/Greenery, which got 8. The replays use the rule player's own
sub-choices, such as tile placement, where the audit used the model's.
The award was the exception: Miner was forced to match the audit.

1. g34cde27c6a42#52, gen 9: Fund Miner award over Convert 8 plants, +3.8 VP.
   **Reasonable move; the gain comes from the rule player's omission.** The
   player leads Miner 22 to 13 and the last award slot is open. The plants
   stay usable, so funding first is a fine order for two moves the model
   planned. Replay: +1.8 VP, below the floor. The gain is mostly the rule
   player not funding the award afterwards. A second rule-player blind
   spot sits underneath: left to choose the award itself, the rule player
   funds Banker, which it trails 3 to 14. That line replays 8.2 VP below
   converting plants. The search did not hit this, because the model picks
   the award there.
2. gc69ce243c50b#53, gen 10: Pass over Greenery standard project, all
   parameters maxed, +3.0 VP. **Rule-player blind spot.** In the greenery
   line, the mover's rule player then spends 8 heat (13 to 5), which lets
   the opponent tie Thermalist for 5 VP. The game log shows the mover's own
   "Convert Heat" action right after the greenery; the server allows it at
   maximum temperature. Greenery and then pass is better by about 2 VP. Replay: +2.5 VP. This position also overrode in the first
   audit's replicate, which labelled it a deterministic-playout artefact.
3. gc32a780a6e68#54, gen 8: Trees over Lava Flows, +6.7 VP. **Order only, size unexplained; this is the swing position for the gate.**
   Both are affordable (42 MC), and both cards get played in every replay.
   Trees also gives 1 plant, which takes the player from 7 to 8 plants, so
   a greenery could follow this generation. That is a reason a player
   might give for Trees first, but it was not traced in the playouts.
   Trees scored above Lava Flows in all four audit runs and the replay
   (+7.5 VP, paired SE 3.9). A difference that large from move order alone
   is not credible. These playouts ended at generation 15.5; the real game ended
   at 10.
4. g91e0b9380b03#50, gen 8: Greenery standard project over Strip Mine,
   +4.4 VP. **Marginal sampling gap.** The mover can't afford both now, but
   Strip Mine gets played later in every Greenery replay. Replay: +1.3 VP;
   first audit: +0.6 VP.
5. gd047149bfa93#31, gen 7: Cupola City over Convert 8 heat, +5.5 VP.
   **Reasonable move; the gain is real.** Cupola City needs oxygen of 9% or less (`tfm.py card`;
   it is now 7%). The heat can wait. In the heat line the rule player never plays Cupola City (0 of
   16). The other runs agree: the replicate had +4.8 VP (not an override),
   the first audit's replicate +2.9, and the replay +3.3. Part of the
   gain is still the rule player's omission: Cupola City stays playable
   next turn. But the closing window makes playing it first a real
   improvement.
6. g29ff69b53750#61, gen 9: City standard project over Greenery standard
   project, +3.9 VP. **Reasonable move; the gain comes from the rule
   player's omission.** Both are affordable (54 MC), and a city
   first lets the planned greenery go next to it. The rule player never
   builds the city in the greenery line, so city VP was 11 vs 5. Replay:
   +3.0 VP.

By distinct position, the 6 overrides are:

| reasonable move, gain real | reasonable move, gain from the rule player's omission | order only, size unexplained | marginal sampling gap | rule-player blind spot | deterministic artefact |
|---|---|---|---|---|---|
| 1 (Cupola City) | 2 (Miner award, City) | 1 (Trees) | 1 (Strip Mine) | 1 (Pass) | 0 |

All four of the reasonable or order-only overrides only change the order
of two moves the model ranked as a plan.

Gate arithmetic, by distinct position:
- Counting only overrides whose gain is real, 1 of 6 is plausible.
- Counting every move a reasonable player would accept, 3 of 6 are
  plausible. That is not a majority.
- A majority (4 of 6) needs Trees/Lava Flows, whose size this section
  calls not credible.

The replicate had no overrides at all (0 of 49). The brief's "no
overrides: stop" condition is met for that run. None of the first audit's 8 override positions overrode again except
Trees and Pass. Lichen/Mining Expedition, UNMI/plants, Magnetizer/Dust
Seals and Aquifer/Greenery now come out within 1–2 VP with SE 0.9–4.5.
Industrial Microbes still beats Asteroid by 8–12 VP, but the model no
longer ranks Asteroid first.

Gaps where search did not override. For each evaluated position, the best
alternative's mean minus the first choice's mean:

| run | ≤ 0 | 0–1 | 1–3 | 3–5 | > 5 | positive gaps blocked by floor only / 2 SE only / both |
|---|---|---|---|---|---|---|
| first audit, run 1 | 26 | 6 | 9 | 4 | 1 | 0 / 5 / 15 |
| first audit, replicate | 29 | 3 | 5 | 3 | 2 | 0 / 5 / 8 |
| after fixes, run 1 | 26 | 6 | 8 | 3 | 0 | 0 / 3 / 14 |
| after fixes, replicate | 32 | 5 | 6 | 4 | 2 | 1 / 6 / 10 |

The 3 VP floor alone blocked only one override across both runs. The 2-SE
test does the work: SEs are now 1–4.5 at generations 4–8, so an override
there needs about 4–11 VP. In the replicate, six gaps of 3–8 VP were
blocked by 2 SE. Examples are Cupola City +4.8 (needed 5.2), Industrial
Microbes over the Magnetizer +7.8 (needed 11.4), and Pass over Convert 8
plants at generation 5 +5.4 (needed 7.1; +4.7 in run 1). On the replays' shared seeds, the paired SE of per-seed differences was
about the same as the unpaired `sqrt(se0² + se1²)`: 3.9 vs 3.7, 2.5 vs
2.4, 2.0 vs 1.8 and 0.8 vs 0.9. Playouts diverge enough that common
random numbers add little correlation. The limit is 16 playouts, not the
formula. With 16 playouts, search is nearly a no-op: 6 and 0 overrides
out of 49.

Playouts still run long. In the replays, gen-7 and gen-8 positions ended
at generations 13.3–15.6; the real games ended at 9–10.

### Rule-player matches (2026-12-10)

`tournament.py --a rule --b random --deals 5 --parallel 8 --max-cost 0.1
--seat-cost 0.01`: rule won all 10 games, VP difference +56.4 per game
(95% interval +36.9 to +75.9), no failed games, $0.

`tournament.py --a rule --b haiku-only --deals 15 --seat-cost 0.2
--max-cost 3 --parallel 8`: Haiku won 22 of 30 games and 11 of 15 pairs;
VP difference (rule − Haiku) −5.1 per game (95% interval −9.7 to −0.4),
no failed games, $1.16. The free rule player is close to Haiku: Haiku
funds 1.7 awards a game and the rule player none; the rule player places
more greeneries (9.5 vs 7.0).
