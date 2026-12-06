# Strength tournament harness: design

Date: 2026-12-05
Status: approved 2026-12-05

## Intent

Tell whether a change to the bot makes it play better. The next pieces of work
(board description for tile placement, playability and milestone/award aids,
a card-buying prompt change, reason-before-choice) are each an experiment, and
Terraforming Mars is high-variance: one game proves nothing. The harness plays
two bot configurations against each other over many deals and reports who is
stronger, by how much, and with what confidence.

## Goals

- One command runs a match between two named bot configurations over N deals
  and prints a results table.
- Deal luck and seat advantage cancel: every deal is played twice with the
  seats swapped (mirrored pairs).
- Unattended and crash-safe: a failed game is recorded and skipped, not fatal;
  a rerun resumes and plays only the missing deals.
- Spend is bounded by a per-run cap and reported.

## Non-goals

- The experiments themselves (aids, prompt changes). They are bot flags that
  the harness passes through; adding them is separate work.
- Comparing git revisions. A configuration is a set of `tfmbot.py` flags in
  the current checkout.
- Rating systems (Elo across many configs), more than 2 players, expansions.
- Any change to the game server.

## Anti-goals

- **False confidence.** Reporting "A is better" from a difference the sample
  cannot support. Always show the interval and the number of pairs.
- **Biased pairs.** A pair whose two games differ in anything other than which
  configuration sits in which seat.
- **Runaway spend.** Launching new games after the cap is reached.
- **Silent loss of games.** A game that crashed or stalled counted as a result,
  or dropped without a mention.

## Approaches considered

1. **Mirrored pairs, head to head (chosen).** For each deal, game 1 has A in
   seat 1 (red, first player) and B in seat 2; game 2 is a clone of game 1's
   starting state with B in seat 1 and A in seat 2. Same corporations offered,
   same starting hands, same deck order per seat. Deal luck and first-player
   advantage largely cancel, so far fewer games are needed.
2. Each configuration against the random bot. Cheap, but random is so weak
   that both versions win easily and differences hide in the VP margin.
3. Unpaired head to head. Simpler, but several times more games for the same
   confidence.

## How it works

### Deals and cloning (verified 2026-12-05)

The server ignores the `seed` sent at creation; every new game draws fresh
randomness. It does support `clonedGamedId`: a game created with
`clonedGamedId=<gameId>` starts from that game's saved version 0, with the
same corporations, hands and deck/RNG state per seat index. Checked on the
local server: a clone dealt identical corporation and card offers to red and
green.

So for each deal the harness creates the original game, then immediately
creates its clone (before either is played), and records both game IDs.
Seat 1 in both games is red and first player; only the configuration
assignment swaps. Once players act differently the games diverge; that is
expected.

### Configurations

Named configurations live in `tournament-configs.json` in the repo root:
`{"<name>": ["<tfmbot flag>", ...]}`. Examples: `"sonnet": ["--strong",
"claude-sonnet-5-5"]`, `"random": ["--chooser", "random"]`. A configuration
cannot set `--player-id`, `--log` or `--max-cost`; the harness owns those.
Comparing a config with itself (A vs A) is allowed and is the null check.

### Running

`tournament.py --a NAME --b NAME --deals N [--parallel 4] [--max-cost 30]
[--seat-cost 3] [--out PATH] [--game-timeout 3600]`.

- Each game runs two `tfmbot.py` processes (one per seat) with
  `--max-cost <seat-cost>` and `--log` under the run's directory. `--parallel`
  counts games in flight.
- Run directory: `tournaments/<A>-vs-<B>/` by default (git-ignored), holding
  `results.jsonl`, the seat logs and the bots' console output.
- Cost cap (my call, from the runaway-spend anti-goal): `--max-cost` covers
  the whole run directory, across resumes, not one launch. Spend is summed
  from every seat log in the directory (the same accounting `tfmbot.py` uses).
  Before launching a game the harness checks that total plus the in-flight
  games' worst case (`2 × seat-cost` each) and does not start a game that
  could cross the cap. To continue past it, rerun with a higher `--max-cost`.
  Random/first configurations cost nothing.
- Timeout: a game whose bots have not both exited after `--game-timeout`
  seconds is killed and recorded as failed (`timeout`).

### Results

One JSONL line per finished game in `results.jsonl`: deal index, which game of
the pair (1 or 2), game ID, which configuration sat in each seat, each seat's
exit code, final VP and TR and MC per seat (read from `/api/player` with that
seat's ID), winner (VP, then MC as the rules' tie-break; equal on both is a
tie), spend per seat, wall time, and a failure reason if any.

A game counts only if both seats exited 0 and the game phase is `end`. A pair
counts only if both its games count; otherwise it is listed as incomplete with
its reasons and left out of the statistics.

Target and replacement (my call): `--deals N` is the target number of
complete pairs. A failed pair is replaced by a fresh deal in the same launch,
up to `N` extra attempts in total; past that the launch stops and says why.

Resume: rerunning with the same run directory reads `results.jsonl`, keeps
complete pairs, and plays new deals until there are `N` complete pairs.

Failure attribution (my call): a failed game names the seat(s) that exited
non-zero or timed out, and therefore the configuration. Failed pairs stay out
of the statistics, because a crash is a bug to fix rather than a playing
result, but the report counts failures per configuration and warns when they
are uneven (one side has more than half again the other's, and at least 2),
since dropping one side's crashed games can bias the result.

### Report

Printed at the end (and on `--report-only`):

- Pairs complete / attempted; games failed with reasons, counted per
  configuration, with the unevenness warning.
- Games won by A, by B, tied (out of 2 × pairs).
- Paired VP difference: for each pair, (A's VP − B's VP) summed over its two
  games. Mean per pair, with a 95% interval (t-distribution over pairs), and
  the same per game (pair mean / 2).
- Pair wins: pairs where A's total VP beats B's, and the reverse.
- Spend: total, per game, per configuration.

No hypothesis-test verdict beyond the interval: if it includes 0, say "no
detectable difference at this sample size".

## Verification

Repo rule: no automated test files. Smoke checks:

- Cloning: the clone's two seats see the same corporation and card offers as
  the original's (done once at design time; the harness re-checks the
  corporation offer of each pair and fails the pair if it differs).
- Free run: `random` vs `first` over 3 deals completes with a report.
- Resume: kill a run mid-way, rerun, confirm only missing deals are played.
- Null check: a small `sonnet` vs `sonnet` run, to see the noise level, before
  spending on a real comparison.

## Left to the builder

- Process management details (subprocess, polling, kill on timeout).
- How the harness creates games: reuse `tfm.py`'s create path, refactored to
  return the created game rather than print, if needed.
- Console progress output while games run.
