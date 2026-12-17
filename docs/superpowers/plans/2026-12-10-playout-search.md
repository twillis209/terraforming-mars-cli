# Playout Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `tfmbot.py --search` seat in which the model ranks up to three
candidate actions at each top-level action menu, rule-based playouts on a
throwaway playout server judge them, and search overrides the model only on a
clear gap. Then measure it in gated steps.

**Architecture:**
- A second game server (port 8081) runs from a RAM disk, so playouts never
  touch the main database.
- `bot/rules.py` is the playout policy.
- `bot/sim.py` copies a live position into the playout server and plays it
  out in worker subprocesses.
- `bot/search.py` wraps the model chooser at the action menu.
- Calibration and an override audit gate the tournament.

**Tech Stack:** Python 3.12 (`.venv`), the upstream Node 26 server, SQLite
(`sqlite3` module), macOS `hdiutil` for the RAM disk.

**Spec:** `docs/superpowers/specs/2026-12-09-playout-search-design.md`

## Global Constraints

- No automated test files in the repo. Smoke scripts live in `/tmp/tfmbot/`
  and run against local servers. Every "test" step below is a smoke script.
- Never `rm -rf`. Delete individual files, or use `hdiutil detach` for the
  RAM disk.
- Nothing in playouts writes to `upstream/db/game.db`. It is opened read-only
  (`file:...?mode=ro` URI).
- `--search` refuses to run unless `tfm.base_url()` is on localhost.
- The playout server runs on port 8081 with its database on a RAM disk.
- Search applies only at "Take your first action" / "Take your next action",
  from generation 4 on (`--search-from-gen`, default 4).
- Defaults: K = 3 candidates, N = 16 playouts each (`--playouts`).
  `--playouts 0` means rank and submit the model's first choice with no
  simulation.
- Override rule: keep the model's first choice unless another candidate's mean
  margin beats it by at least 2 × sqrt(se_first² + se_other²).
- Any search failure falls back to the model's first choice and is logged.
- API spend ceilings, enforced by flags, not estimates: Task 4 smoke
  `--max-cost 0.5` on the seat; Task 6 audit `--max-cost 1` (the audit stops
  when its chooser reaches it); rule vs Haiku `--max-cost 3`; tournament
  `--max-cost 8` (16 if extended to 30 pairs, which needs the user's word).
  Total ceiling without the extension: $12.50.
- Version 1 cheats: playouts use the real deck order and the opponent's hand.
- Use the existing commit style. Commits end with the attribution line from
  the session.

## Review Focus

1. **Stale snapshot:** the latest save is not the position on screen (for
   example, a mid-turn sub-prompt). The snapshot check must refuse, and search
   must fall back. Task 3's smoke forces this case.
2. **Playout server down or full:** sim calls fail. The seat must fall back
   and keep playing, not exit. Task 4's smoke stops the playout server
   mid-game.
3. **Candidate needs a follow-up prompt** (Fund an award → which award, a
   card with targets). The forced response must still be complete and
   accepted. Task 4's smoke covers an award and a card with a choice.
4. **Seat colours in clones** differ from the original game. Identify the
   mover by seat index in the serialised players list, not by colour. Task 3's
   smoke checks the mover's margin sign against a known position.
5. **Main database untouched:** its row count and file size are the same
   before and after a smoke. Tasks 3 and 4 assert this.

---

### Task 1: Playout server on a RAM disk, and a base-URL override

**Files:**
- Create: `scripts/playout-server` (bash; subcommands `start`, `stop`,
  `status`, `wipe`)
- Modify: `tfm.py` (`base_url()`)
- Modify: `CLAUDE.md` (a short "Playout server" bullet group under "Run the
  headless bot")

**Interfaces:**
- Produces: the playout server at `http://localhost:8081`, with its database
  at `/Volumes/TFMPlayout/work/db/game.db`.
- Produces: `tfm.base_url()` honours the environment variable
  `TFM_BASE_URL` before `config.json`.
- Produces: `scripts/playout-server start` is idempotent and exits 0 once
  `GET /` returns 200. `stop` kills the node process and detaches the disk.
  `wipe` is stop then start.

- [ ] **Step 1: Write the smoke** `/tmp/tfmbot/ps_smoke.sh`.
  - `scripts/playout-server start`.
  - `TFM_BASE_URL=http://localhost:8081 python3 tfm.py create --players 2`
    succeeds.
  - The main DB row count (`sqlite3 upstream/db/game.db 'select count(*) from games'`)
    is unchanged across the create.
  - `/Volumes/TFMPlayout/work/db/game.db` exists.
  - `scripts/playout-server stop`, after which port 8081 is closed.
  - Print `PS OK`.
- [ ] **Step 2: Run it.** Expected: it fails, because the script does not
  exist.
- [ ] **Step 3: Implement.**
  - RAM disk: 1 GB via
    `hdiutil attach -nomount ram://2097152` + `diskutil erasevolume HFS+ TFMPlayout <dev>`.
  - Working directory: `/Volumes/TFMPlayout/work`, with symlinks to the
    upstream `build`, `assets` (if present) and `node_modules` that the
    server needs at runtime. Find out by starting it and reading errors.
  - Start: `HOST=localhost PORT=8081 node <upstream>/build/src/server/server.js`
    with that working directory, using Node 26 (the launchd plist's PATH),
    in the background. Write its pid to `/Volumes/TFMPlayout/server.pid` and
    its log to `/Volumes/TFMPlayout/server.log`.
  - `base_url()`: `os.environ.get("TFM_BASE_URL")` first.
- [ ] **Step 4: Run the smoke.** Expected: `PS OK`.
- [ ] **Step 5: Commit.**
  `git add scripts/playout-server tfm.py CLAUDE.md && git commit -m "Add RAM-disk playout server and TFM_BASE_URL override"`

### Task 2: Rule-based player

**Files:**
- Create: `bot/rules.py` (port `/tmp/tfmbot/rulebot.py`)
- Modify: `tfmbot.py` (`--chooser rule`, `make_chooser`)
- Modify: `tournament-configs.json` (add `"rule": ["--chooser", "rule"]`)

**Interfaces:**
- Produces: `RuleChooser(seed: int | None)`, with `.observe(player: dict) -> None`
  and `.choose(q: Question) -> Decision`. Every Decision has `model="rule"`.
  Behaviour is as the spec's `bot/rules.py` section describes. It never
  chooses Undo or Sell patents at the action menu.
- Produces: `tfmbot.py --chooser rule --seed N`.

- [ ] **Step 1: Write the smoke** `/tmp/tfmbot/rule_smoke.sh`.
  - On the main server, run `.venv/bin/python tournament.py --a rule --b random --deals 2 --parallel 4 --out /tmp/tfmbot/t-rule-random`.
  - Expected: 4 games, no failures, and the report prints.
  - Print `RULE OK` and the VP difference.
- [ ] **Step 2: Run it.** Expected: it fails with "unknown configuration
  'rule'".
- [ ] **Step 3: Implement** `bot/rules.py` from the spike, plus the
  `tfmbot.py` and config entries.
- [ ] **Step 4: Run the smoke.** Expected: `RULE OK`, with rule well ahead of
  random (spike: rule games end around generation 13).
- [ ] **Step 5: Commit.**
  `git commit -m "Add rule-based chooser (--chooser rule)"`

### Task 3: `bot/sim.py` — snapshot, playout, evaluate, cleanup

**Files:**
- Create: `bot/sim.py`
- Create: `bot/playout_worker.py` (a subprocess entry point)

**Interfaces:**
- Consumes: `RuleChooser` (Task 2), the playout server and `TFM_BASE_URL`
  (Task 1).
- Produces:
  - `class SimError(Exception)`.
  - `MAIN_DB = ROOT / "upstream/db/game.db"`,
    `PLAYOUT_DB = Path("/Volumes/TFMPlayout/work/db/game.db")`,
    `PLAYOUT_URL = "http://localhost:8081"`.
  - `game_id_of(player: dict) -> str`: the game id for a live seat view (the
    `game_results` and `participants` tables, or the view's `id` field,
    whichever upstream exposes; read the view).
  - `snapshot(game_id: str, view: dict) -> tuple[str, int]`:
    - Read the latest save of `game_id` from `MAIN_DB` (read-only).
    - Check it is current: the serialised `generation` equals the view's;
      `activePlayer` is the viewing seat's id; `gameAge` equals the view's
      `gameAge`. Otherwise raise `SimError("stale snapshot")`.
    - Set `gameOptions.undoOption = false` in the copy.
    - Insert it into `PLAYOUT_DB` as save 0 of a fresh id.
    - Return `(snap_id, mover_seat_index)`.
  - `snapshot_save(game_id: str, save_id: int) -> tuple[str, int]`: the same
    copy from a given save, without the currency check. The mover is the
    seat index of the saved `activePlayer`. `snapshot` uses it after the
    check; calibration, audit and smokes use it directly.
  - `playout(snap_id: str, mover: int, response: dict | None, seed: int, max_steps: int = 4000) -> int | None`:
    - Clone on the playout server (`clonedGamedId`, with retry on 429).
    - Submit `response` as seat `mover`, then let `RuleChooser`s play both
      seats to the end.
    - Return the mover's final VP minus the opponent's, or None on a
      rejected first response, a stuck game or the step limit.
    - Record the clone's id for cleanup.
  - `evaluate(snap_id: str, mover: int, responses: list[dict | None], n: int, workers: int = 8, time_limit: float = 120.0) -> list[tuple[float, float, int]]`:
    - Return (mean, standard error, count) per response.
    - Spread the work over `workers` subprocesses of `bot/playout_worker.py`.
      Arguments go in as JSON on stdin, and results come back as JSON lines.
      Do not use `multiprocessing.Pool`: it hung in the spike.
    - After `time_limit`, kill the workers and use what has returned.
  - `cleanup(game_ids: Iterable[str]) -> None`: delete those games from the
    `PLAYOUT_DB` tables `games`, `participants`, `game_results` and
    `completed_game`.
- `playout` and the workers set `TFM_BASE_URL=PLAYOUT_URL`. Nothing here
  writes `MAIN_DB`.

- [ ] **Step 1: Write the smoke** `/tmp/tfmbot/sim_smoke.py`.
  1. Run `snapshot_save("g68c0cdac237b", 24)`: a finished tournament game,
     at generation 6.
  2. Build the five top-level responses for that position the way the spike
     did, through a forcing chooser.
  3. `evaluate(..., n=24)`. Expected: "Pass" and "Fund an award" means are
     each at least 3 VP below the best of the other three. The spike gave
     −32.8 and −39.6 against about −27.
  4. Run a fake view with the wrong `gameAge` through `snapshot`. Expected:
     `SimError`.
  5. Afterwards, `cleanup`. Then check that the playout DB has no rows for
     those ids, and that the main DB row count and file size are unchanged.
  6. Print `SIM OK`, the means and the wall time.
- [ ] **Step 2: Run it.** Expected: `ModuleNotFoundError: bot.sim`.
- [ ] **Step 3: Implement** `bot/sim.py` and `bot/playout_worker.py`.
- [ ] **Step 4: Run the smoke.** Expected: `SIM OK`, with wall time under
  60 s for 120 playouts.
- [ ] **Step 5: Run about 1,000 playouts** in a loop with the smoke's
  helper. Record the playout server's RSS (`ps -o rss`) every 100 playouts.
  Ledger the finding. If memory grows without bound, add a restart in
  `scripts/playout-server` between games and note it.
- [ ] **Step 6: Commit.**
  `git commit -m "Add playout simulation on the playout server"`

### Task 4: Search chooser and tfmbot flags

**Files:**
- Create: `bot/search.py`
- Modify: `bot/resolve.py` (hide the Undo option in `h_or` from every
  chooser)
- Modify: `tfmbot.py` (`--search`, `--playouts N`, `--search-from-gen G`;
  the localhost check; log fields)
- Modify: `tournament.py` and `bot/match.py` (`--set KEY=VALUE`, repeatable,
  passed to `tfm.py create` for both games of a deal)
- Modify: `tournament-configs.json` (`"haiku-search": ["--strong","claude-haiku-5-5","--search"]`,
  `"haiku-rank": ["--strong","claude-haiku-5-5","--search","--playouts","0"]`)
- Modify: `CLAUDE.md` (`--search` bullet; tournament `--set`)

**Interfaces:**
- Consumes: `snapshot`, `evaluate`, `cleanup`, `SimError` (Task 3); the
  model chooser (`bot/llm.py` `LLMChooser.choose`).
- Produces:
  - `candidates(waiting_for: dict) -> list[Candidate]`, where
    `Candidate = (label: str, top_index: int, sub_label: str | None)`.
    - There is one candidate per enabled card under "Play project card", and
      one per enabled standard project under "Standard projects".
    - Every other top-level option is one candidate.
    - Sell patents and Undo are excluded.
  - `class SearchChooser`, created as
    `SearchChooser(inner, playouts: int, from_gen: int, k: int = 3)`.
    - It wraps the model chooser. It has `.observe(player)`, and
      `.decide(player) -> tuple[dict, list] | None`. `decide` returns
      `(response, decisions)` for the action menu, or None to defer to the
      normal resolve path.
    - `.last_search: dict` holds the log fields: candidates, the model's
      order, means, standard errors, counts, the pick, `overrode`, seconds
      and any error.
  - Ranking question: one strong-tier `Question(kind="rank", ...)`, with
    labels being the candidate labels, `min=1`, `max=3`. The model returns
    up to 3 indices, best first. `bot/llm.py` must accept the
    order-significant multi-select. Check `answer_schema` and
    `check_indices` and add a `rank` kind if needed.
  - Forced response for a candidate: `resolve()` with a chooser that answers
    the top "or" with `top_index` and the "Play project card" / "Standard
    projects" question with `sub_label`, then delegates to `inner`. Payment
    stays in code.
  - In `tfmbot.play`, at an action menu with `--search`, call
    `chooser.decide(player)` before `resolve`. Log `last_search` in the
    record's extra fields.

- [ ] **Step 1: Write the smoke** `/tmp/tfmbot/search_smoke.sh`.
  1. Start the playout server.
  2. Create a 2-player main-server game with `--set undoOption=true`. Seat A
     runs `tfmbot.py --search --playouts 8 --search-from-gen 1 --strong claude-haiku-5-5 --max-cost 0.5`
     and seat B `--chooser rule`.
  3. Let it play until generation 5, then stop both.
  4. Expected:
     - At least 10 logged searches with means.
     - At least one of them included a "Fund an award" or card candidate
       whose forced response was accepted (none with `error: rejected`).
     - Main DB row growth limited to the one real game.
  5. Restart seat A, then `scripts/playout-server stop` mid-game. Expected:
     the next decisions log `error` with a fallback, and the seat keeps
     playing for 3 more decisions.
  6. Print `SEARCH OK`. Model cost is a few cents.
- [ ] **Step 2: Run it.** Expected: it fails with "unrecognized arguments:
  --search".
- [ ] **Step 3: Implement** in the order: `candidates`, the forcing chooser,
  the rank question in `bot/llm.py`, `SearchChooser.decide` with the override
  rule, the `tfmbot.py` wiring, Undo hiding, and `tournament.py --set`.
- [ ] **Step 4: Run the smoke.** Expected: `SEARCH OK`.
- [ ] **Step 5: Run the repo's existing smoke suite**
  (`/tmp/tfmbot/s2final.sh`, or whatever produced `s2final.out`). Expected:
  `ALL OK`. Undo hiding and `--set` must not break it.
- [ ] **Step 6: Commit.**
  `git commit -m "Add playout search chooser (--search) and tournament --set"`

### Task 5: Calibration (gate 1)

**Files:**
- Create: `bot/calibrate.py` (`python -m bot.calibrate --games 60 --per-game 4`)
- Modify: the spec's Results section

**Interfaces:**
- Consumes: `snapshot_save`, `evaluate([None], ...)` (Task 3).
- Produces:
  - Positions: from finished games in `tournaments/*/results.jsonl`, sample
    save ids at action menus spread over generations 4–10.
  - Predicted mover margin: the mean of 16 unforced playouts. Actual: that
    seat's final VP margin, from the results record.
  - Printed per generation band (4–5, 6–7, 8–10): n, Pearson correlation,
    mean error, mean absolute error.

- [ ] **Step 1: Run** `.venv/bin/python -m bot.calibrate --games 60 --per-game 4`.
  Expected: a table, taking about 4 minutes.
- [ ] **Step 2: Record** the table in the spec under "Results / Calibration".
- [ ] **Step 3: Apply the gate.** If the correlation from generation 6 on is
  under 0.5, stop the plan here. Ledger it and report to the user with the
  table: the rule player needs work before search is worth measuring.
  Otherwise continue.
- [ ] **Step 4: Commit.** `git commit -m "Add playout calibration; record results"`

### Task 6: Override audit (gate 2) and rule-player matches

**Files:**
- Create: `bot/audit.py` (`python -m bot.audit --positions 50 --max-cost 1`)
- Modify: the spec's Results section

**Interfaces:**
- Consumes: `snapshot_save`, `SearchChooser` (Task 4).
- Produces: for each sampled position (generations 4–10, finished
  tournament games):
  - Clone it into the playout server.
  - Run `SearchChooser.decide` on the mover's live view of the clone, with
    `--playouts 16` and the Haiku model, without submitting.
  - Print: the position, the candidates and means, the model's order, the
    pick, whether search overrode the model, and the model's reason for its
    first choice.
  - Summary: the override rate, and the mean claimed gain when overriding.
  - Cost is about $0.01 a position.

- [ ] **Step 1: Run** `.venv/bin/python -m bot.audit --positions 50 --max-cost 1 > /tmp/tfmbot/audit.txt`.
  Expected: 50 entries and a summary.
- [ ] **Step 2: Read every override.** Classify each as plausible, noise or
  rule-player blind spot (for example, never funding awards). Record the
  counts and three examples in the spec.
- [ ] **Step 3: Apply the gate.** If most overrides are blind spots or
  nonsense, stop and report to the user with the classification. Otherwise
  continue.
- [ ] **Step 4: Run the rule-player matches.** First
  `tournament.py --a rule --b random --deals 5 --parallel 8 --max-cost 0.1`.
  Then `tournament.py --a rule --b haiku-only --deals 15 --seat-cost 0.2 --max-cost 3 --parallel 8`.
  Record both results in the spec. They are for curiosity, not a gate.
- [ ] **Step 5: Commit.** `git commit -m "Add search override audit; record audit and rule-player results"`

### Task 7: Tournament (gate 3)

**Files:**
- Modify: the spec's Results section

- [ ] **Step 1: Run** `scripts/playout-server start`, then this, detached as
  in earlier runs:
  `caffeinate -i .venv/bin/python tournament.py --a haiku-search --b haiku-rank --deals 15 --parallel 2 --seat-cost 0.3 --max-cost 8 --game-timeout 14400 --set undoOption=true`.
  Expected: it runs for hours.
- [ ] **Step 2: Monitor.** Use a Monitor until-loop on the process, re-armed
  every 30 minutes. If games time out, ledger it, raise `--game-timeout`, and
  resume.
- [ ] **Step 3: Apply the spec's rule.** If the interval spans 0 and the mean
  is above 0, ask the user before extending with `--deals 30 --max-cost 16`
  (resume). If the mean is below 0, stop
  and summarise the override log.
- [ ] **Step 4: Record** the report in the spec, with:
  - the override rate from the seat logs;
  - the mean claimed gain;
  - search seconds per game.
- [ ] **Step 5: Commit.** `git commit -m "Record playout search tournament results"`

---

## Addendum (2026-12-10): fixes after gate 2

Gate 2 stopped the plan before Task 7. The override audit found the 2-SE rule
fires on near-deterministic late-game playouts (standard error about 0), plus
two marginal gaps and an unresolved possible slot bias in `evaluate`. The user
chose to fix these and repeat the audit before any tournament. Tasks 8–9 run
before Task 7; Task 7 runs only if Task 9's gate passes.

### Task 8: Override rule floor, common random numbers, slot-bias check

**Files:**
- Modify: `bot/sim.py` (`evaluate`, playout rule-player epsilon)
- Modify: `bot/rules.py` (`epsilon`)
- Modify: `bot/search.py` (override rule)
- Modify: `tfmbot.py` (`--min-gap`)
- Modify: `bot/audit.py` (`--min-gap` is passed through)
- Modify: `CLAUDE.md` (one line)

**Interfaces:**
- `evaluate(...)` uses common random numbers: replicate k of every response
  uses the same seed, so the rule players make the same random choices and
  differences between responses are not inflated by independent noise. The
  signature is unchanged.
- Override rule: an override needs a gap of at least
  `max(2 × sqrt(se_first² + se_other²), min_gap)`. `min_gap` defaults to 3.0 VP
  (`--min-gap`). `SearchChooser(inner, playouts, from_gen, k=3, min_gap=3.0)`.
  NaN and count-0 handling are unchanged.
- The log records `min_gap`.
- Stochastic playouts: `RuleChooser(seed, epsilon=0.0)`. With probability
  `epsilon`, at the top-level action menu, it picks uniformly among the legal
  options other than Undo and Sell patents instead of its rule. Playouts
  (`bot/sim.py`) use `epsilon=0.15`. `--chooser rule` seats keep 0. This
  gives late-game playouts a real spread, so a deterministic game-length
  artefact no longer looks certain. The audit's deterministic overrides had
  gaps of 1.2–6.6 VP, so the 3 VP floor alone would not remove them all.

- [ ] **Step 1: Slot-bias smoke** `/tmp/tfmbot/slot_smoke.py` (free).
  - For 5 saved positions (generations 5–9), evaluate the same response in two
    slots, `[r, r]`, with n=60.
  - Report the per-position gap and the pooled mean gap with its standard
    error.
  - Run it before changing `evaluate` (expected: it shows whether the earlier
    3.3–3.5 VP gap recurs), and again after common random numbers (expected:
    the gap is exactly 0 for identical responses with identical seeds, or the
    smoke explains why not).
  - If before-CRN shows a pooled gap more than 3 standard errors from 0,
    find and fix the cause; record it in the report.
- [ ] **Step 2: Implement** common random numbers in `evaluate`, playout
  epsilon, and the override floor in `search.py`, `tfmbot.py` and `audit.py`.
  Check with the Task 6 deterministic position `g4ebe48e09c95` save 59
  (generation 9): with epsilon 0.15 the playout standard error at n=16 is
  above 0.5 for both of its candidates.
- [ ] **Step 3: Override smoke.** Feed `SearchChooser`'s override function
  synthetic results:
  - (mean, se) pairs with se = 0 and a gap of 1 VP: expected no override;
  - a gap of 4 VP: expected override;
  - se = 2 with a gap of 4: expected no override (2 × sqrt(8) ≈ 5.7).
- [ ] **Step 4: Rerun calibration** briefly to confirm epsilon did not break
  prediction: `python -m bot.calibrate --games 20 --per-game 4`. Expected:
  the correlation from generation 6 on stays at or above 0.6. Record it in the
  report, not the spec.
- [ ] **Step 5: Run** `/tmp/tfmbot/sim_smoke.py` and
  `/tmp/tfmbot/all_smoke.sh`. Expected: `SIM OK` and `ALL OK`.
- [ ] **Step 6: Commit.**
  `git commit -m "Search: override floor, stochastic playouts, common random numbers"`

### Task 9: Repeat the override audit (gate 2 again)

**Files:**
- Modify: the spec's Results section (a new "Override audit, after fixes"
  subsection; earlier results stay)

- [ ] **Step 1: Run** `.venv/bin/python -m bot.audit --positions 50 --max-cost 1`
  with the same seed as the first audit, and record the output to
  `/tmp/tfmbot/audit2.txt`. Run the replicate the same way the first audit did.
- [ ] **Step 2: Classify** every override by distinct position, as the
  corrected first audit did. Replay-check every override whose standard error
  is below 1, not just a sample.
- [ ] **Step 3: Record** the counts, override rate, mean claimed gain and every
  override (one line each) in the spec, beside the first audit's numbers.
- [ ] **Step 4: Gate.** If most distinct override positions are plausible, or
  there are no overrides, continue to Task 7. Otherwise stop and report. If
  there are no overrides at all, also stop and report: search would be a
  no-op, and the tournament would measure nothing.
- [ ] **Step 5: Commit.** `git commit -m "Record override audit after fixes"`

## Addendum 2 (2026-12-10): rule+search

**Spec:** `docs/superpowers/specs/2026-12-10-rule-search-design.md`. The
Global Constraints above still bind (no test files; smokes in `/tmp/tfmbot/`;
nothing writes the main DB from playouts; main server untouched).

### Task 10: `propose="all"` and `select="best"`

**Files:** modify `bot/search.py`, `tfmbot.py`, `tournament-configs.json`, `CLAUDE.md`.

**Interfaces:**
- Produces: `SearchChooser(inner, playouts, from_gen, k=3, min_gap=3.0,
  propose="rank", select="override", max_candidates=0)`;
  `best(results: list[tuple[float, float, int]]) -> int`.
- Consumes: `candidates`, `forced_response`, `override`, `sim.evaluate` (unchanged).

- [ ] Smoke first (`/tmp/tfmbot/best_smoke.py`): `best([(1,1,4),(3,1,4),(3,1,4)]) == 1`;
  `best([(2,0,4),(2,0,4)]) == 0`; `best([(nan,nan,0),(-5,1,4)]) == 1`;
  `best([(nan,nan,0)]) == 0`. Run it; expect ImportError.
- [ ] Add `best` and the three constructor parameters. In `decide`, with
  `propose="all"`: resolve the menu with the inner chooser, map the response
  to its candidate (same option index and card name), put it first, append
  the rest in menu order, apply `max_candidates`. Skip the ranking question.
  Log `propose` and `select`; the rank row has model `search`, cost 0.
- [ ] `tfmbot.py`: `--search-propose`, `--search-select`, `--max-candidates`;
  defaults depend on `--chooser` as the spec says.
- [ ] Configs `rule-search`, `rule-search-override`; one `CLAUDE.md` bullet.
- [ ] Run the smoke (expect all pass) and `/tmp/tfmbot/all_smoke.sh` (existing
  LLM-path smokes still pass).

### Task 11: Timing game

- [ ] `tournament.py --a rule-search --b rule --deals 1 --set undoOption=true` with the
  playout server up. Record: wall time per game, searched decisions, candidates
  per decision, seconds per search, how often the pick differs from the rule
  player's own. Choose `--playouts` and `--max-candidates`; write them into
  the config and the spec's Results section.

### Task 12: `rule-search` vs `rule`, 20 pairs (needs the user's word to launch)

- [ ] Run under `nohup caffeinate -i`. Record VP difference per game with its
  95% interval in the spec. Stop here; the Haiku match is a separate decision.
