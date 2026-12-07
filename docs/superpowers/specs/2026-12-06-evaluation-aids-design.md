# Bot strength programme: design

Date: 2026-12-06
Status: approved 2026-12-06 (revised after review by Fable)

## Intent

Make the bot play better, one measured change at a time. Each change is a
switchable `tfmbot.py` flag compared in a tournament (`tournament.py`) against
the current default, so we keep only what helps.

## Evidence (what actually goes wrong)

From the four post-fix Sonnet-vs-Sonnet games (`tournaments/sonnet-vs-sonnet/`,
8 seats), checked by hand and by Fable's review:

- **Thin economy, standard-project heavy** (every seat). Buys 0–3 of 10
  starting cards and about one card per generation, then spends MC on standard
  projects: up to 8 asteroids or 6 power plants in one seat.
- **Few cities** (one seat in eight built any).
- **Milestones declined:** "Claim a milestone" appears in the menu without
  naming which one, and was declined four times when claimable.
- **Award rule wrong in the system prompt:** it says second place scores 2 VP;
  in a 2-player game second place scores nothing and a tie for first gives
  both players 5 (upstream `calculateVictoryPoints.ts`, `giveAwards`).
- **Tile placement was blind** until 9db4e12 (space x/y missing). Fixed.

Not supported by the evidence any more: "never funds awards" (in the
Claude-vs-random game the opponent had funded all three by generation 4; post-
fix seats do fund) and the "Heather isn't offered" loop (a menu-label bug fixed
in ab2cbe6).

## Goals and order

1. **Award rule fix** in the system prompt. A bug fix, not a flag.
2. **Measurement upgrade:** tournament records per-seat play counters
   (cities, greeneries, cards played, cards bought, standard projects used by
   type, milestones claimed, awards funded) and the report shows means per side.
   Then extend the Sonnet-vs-Sonnet null run to about 10 pairs to size later
   comparisons.
3. **Economy prompt experiment** (`--prompt economy`): system-prompt strategy
   text that corrects the under-buying and standard-project habit. Tournament
   against the default.
4. **Playability aid** (`--aids playable`), honest version, on the hand and on
   card offers (research buy, draft, starting buy); plus naming claimable
   milestones in the "Claim a milestone" menu label (bug-fix grade: no flag).
5. **Award standings and city value** (`--aids awards,cities`), shown at action
   time. Tournament.

Steps 1–3 are the first implementation plan; 4–5 the second, after step 3's
result.

## Non-goals

- Card value / ROI formula, per-game plan file, lookahead.
- A game-clock estimate (status already shows steps left; in 2-player games the
  bot itself sets the pace, so a pace estimate is the shakiest "fact").
- Hard-coded milestone thresholds (the server's `claimable` flag and scores,
  plus thresholds already in the system prompt, suffice).
- Expansions.

## Anti-goals

- **Wrong facts.** Where the server doesn't say why something is so, say less.
- **Bundled experiments.** One change per tournament; a tier change is its own
  flag.
- **Shipping on hope.** A flag becomes default only after its tournament shows
  a gain (interval above 0) or the user decides otherwise with the numbers.

## Design

### 1. Award rule fix

`bot/llm.py` `SYSTEM_PROMPT` awards line becomes: at game end the leader of
each funded award gets 5 VP; in a 2-player game second place gets nothing, and
a tie for first gives both 5. Funding costs 8/14/20 MC; at most 3 funded.

### 2. Counters and null extension

`bot/match.Game.record` adds `counters` per seat, from the final game state
where possible (tiles by color from `spaces`; `tableau` length minus the
corporation for cards played; milestones/awards by owner color) and from the
seat's JSONL log otherwise (cards bought = chosen indices on buy questions;
standard projects = chosen labels in the standard-projects question, by
project). `bot/stats.summarize` adds `counters` = mean per side over complete
games; `format_report` prints them as a compact table.

Then `tournament.py --a sonnet --b sonnet --deals 10` (resumes the existing
2 pairs; about $10 more). Its pair-difference spread sizes later runs:
pairs needed ≈ (2 × 2.1 × sd / target)², target 10 VP per pair (5 per game).

### 3. Economy prompt (`--prompt economy`)

`tfmbot.py --prompt {default,economy}`; `LLMChooser` takes the variant. The
economy variant replaces the "General strategy" paragraph's early-game lines:

- Generations 1–4: cards are the main engine. Buy every card you can
  realistically play within about three generations, as long as you keep
  enough MC to play the best of them; a hand of 6–10 cards is normal early.
- Standard projects are the least efficient way to spend MC (asteroid 14 MC
  per TR; power plant rarely pays back). Use them when no card in hand is
  playable and worth its cost, or late in the game to finish parameters or
  convert spare MC to VP.
- Cities: a city next to your greeneries scores 1 VP per adjacent greenery at
  game end and gives +1 MC production; plan city spots next to greenery space.

Everything else in the prompt is unchanged. The new text is the variant's only
difference, so a tournament compares exactly this.

Tournament: `sonnet-economy` vs `sonnet`, pairs sized from step 2 (expected
10–15; at about $1.20 per pair, ~$12–18).

### 4. Playability (second plan; outline)

- Requirements come from upstream card source (`requirements: {temperature:
  -14}`, `{oceans: 3, max}`, `{tag: Tag.SCIENCE, count: 3}`,
  `{greeneries: 1}`, `{production: Resource.ENERGY}`, ...), parsed like
  `bot/corps.py` parses corporations, not from `cards.json`'s scraped text.
  Tag counts include wild tags; event cards' tags don't count.
- Tags, per card: `playable now` only when listed in the pending play option;
  `can't afford: costs X, you can pay at most Y` only when cost exceeds the
  maximum payable; `needs <req> (now <value>)` / `window closed` for unmet or
  passed global requirements; otherwise `not playable now (reason not
  known)`. Shown on the hand and on card offers being bought or drafted.
- "Claim a milestone" option label names the claimable milestones.

Amended 2026-12-07 (planning part 2, from reading upstream):

- Requirements come from `upstream/src/genfiles/cards.json` (build output,
  structured `requirements`), not parsed TypeScript. Missing file: no facts.
- Requirement bonuses exist (Adaptation Technology, Inventrix, Special Design,
  ...), so computed requirements are stated as facts, `requires X (now Y)`,
  never as "not playable" or "window closed". `playable now` / `not playable
  now` only in the top-level action menu, from the server's Play project card
  list. Unchecked requirement kinds: `has other requirements (not checked)`.
- "Can pay at most Y" dropped: payment options exist only inside the play node.
- The milestone label lists the child options of "Claim a milestone" (the
  server offers only claimable ones). Awards are not named this way.

### 5. Awards and cities (second plan; outline)

- Funded awards: current standings (you vs opponent) with "you are winning /
  losing / tied (5 VP each)". Unfunded: standings plus funding cost.
- City value at action time: in the summary, "best open city spot: N adjacent
  greeneries (space id)"; Capital also counts oceans. A space prompt counts as
  a city placement only by the tile type in its title ("city tile"), not any
  title containing "city" (Industrial Center's "adjacent to a city tile").

Amended 2026-12-07: a city scores 1 VP per adjacent greenery of any owner
(`calculateVictoryPoints.ts`). Legal city spaces are computed (land, no tile,
no other player's marker, not adjacent to a city, not Noctis `31`) only on
Tharsis; other boards get no city line. Award lines need 2 players and
non-empty scores (scores are empty for unfunded awards once 3 are funded).

## Verification

No automated test files (repo rule); smoke scripts in `/tmp/tfmbot/`.

- Award line: read the prompt; one random-chooser game unaffected.
- Counters: a free random-vs-first tournament run shows the counter table;
  numbers checked by hand against one game's final board.
- Economy flag: `--dry-run` with `--prompt economy` shows the variant text in
  the request (log the system prompt hash per decision); default unchanged.
- Each tournament result is reported whatever it is, with the counters.

## Left to the builder

- Counter extraction details and table layout.
- Exact wording of the economy variant within the three points above.

## Results

### Economy prompt, Haiku screen (2026-12-06)

`haiku-economy` vs `haiku-only`, 14 mirrored pairs (28 games, no failures),
$2.36 total ($0.08 per game). Stopped one pair short of 15 by the run's $3 cap.

- VP difference (economy − default) per game: **+1.1, 95% interval −2.8 to
  +5.0** — no detectable difference. (At 10 pairs it read +3.0, −0.7 to +6.6;
  it regressed as pairs were added.)
- Games won 16–12; pairs won 8–5 (1 tied).
- Behaviour changed (means per game, economy vs default): standard projects
  4.6 vs 7.5 (asteroid 1.9 vs 3.2, power plant 0.6 vs 1.6), cards played 20.4
  vs 17.8, cards bought 22.5 vs 20.8 — the intended direction. Awards funded
  also rose (1.8 vs 1.1), which the prompt text does not mention. Cities
  (1.2 vs 1.3) and milestones (1.3 vs 1.6) did not move.

Decision: per the plan, no Sonnet confirmation (the Haiku interval was not
above 0). `default` stays the default; `economy` remains available as a flag.
The separate Sonnet null-run extension was dropped (user ruling, to cut spend).

Caveat (from the final review): the Haiku screen is a weak proxy here. The
habits the prompt targets were observed on Sonnet and are much milder on Haiku:

| per seat | starting cards bought (of 10) | research offers bought | standard projects per generation |
|---|---|---|---|
| Sonnet default (8 seats) | 1.9 | 21% | 0.94 |
| Haiku default (28 seats) | 4.25 | 44% | 0.73 |

So the result shows the prompt does not help Haiku detectably; whether it
helps Sonnet is open (a Sonnet run, ~10 pairs at ~$1.20 each, would settle
it). The interval also does not rule out a 5 VP/game gain even for Haiku.
Screening on Haiku is sound for changes whose target behaviour Haiku shares;
check that before relying on it.

Pairing works well: with 14 pairs the 95% interval is about ±4 VP per game, so
a 5 VP/game effect is detectable at ~10–15 pairs.

### Part 2 aids, Haiku screens (2026-12-07)

Both against `haiku-only`, with the milestone-label fix on both sides. Each run
was capped at $3.30, raised from $3 after the Mac slept mid-run and the cut-off
games' spend counted against the cap. Interrupted games were replayed.

| run | pairs | VP diff per game (95% interval) | games won | spend |
|---|---|---|---|---|
| `--aids playable` | 15 | −0.1 (−3.6 to +3.4) | 14–16 | $2.46 |
| `--aids awards,cities` | 14 | +0.1 (−5.3 to +5.6) | 14–14 | $2.57 |

No detectable difference in either run. The awards-and-cities run had one
failed game, blamed on A; it was a DNS failure at the start of the sleep, not
the aid.

Behaviour (means per game, aid vs baseline):
- `playable`: cards played 17.7 vs 16.6, bought 19.7 vs 19.0; the rest flat.
  Haiku already sees which cards are playable in the action-menu label, so the
  aid adds only reasons and requirement facts on offers.
- `awards,cities`: cities 1.6 vs 1.2 (City standard project 0.5 vs 0.0),
  awards funded 1.5 vs 1.1; VP unchanged.

Confound found during these runs: after each accepted move the bot used the
server's response view, which has no board coordinates. So about 77–80% of
tile-placement prompts showed bare space ids, in these runs and in part 1. The
city aid partly stood in for the missing board information. All results so far
are with mostly blind placement. Fixed afterwards; rescreen if needed.

Decision: per the plan, neither flag becomes default. Both stay available.
Milestones claimed: 1.5 vs 1.3 and 1.4 vs 1.4. The label fix is on both
sides, so its effect is not measured here.

### Awards and cities rescreen, Haiku, board coordinates fixed (2026-12-07)

`haiku-awards-cities` vs `haiku-only`, 15 pairs, no failed games, $2.40:
−0.9 VP/game, 95% interval −4.6 to +2.9; games won 15–15, pairs 8–7. No
detectable difference. Behaviour (aid vs baseline): cities 2.3 vs 1.5 (City
standard project 1.0 vs 0.1), awards funded 1.7 vs 1.0, greeneries 7.0 vs 7.6.
The aid changes play but not score on Haiku. Next: the same screen on Sonnet
(`sonnet-awards-cities` vs `sonnet`).
