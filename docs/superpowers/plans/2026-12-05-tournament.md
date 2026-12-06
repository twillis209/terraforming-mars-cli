# Tournament Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tournament.py` plays two named bot configurations against each other over mirrored deals and reports who is stronger, with an interval.

**Architecture:** `bot/stats.py` turns game records into a summary and a text report (pure functions). `bot/match.py` loads configurations, creates an original+clone game pair, launches the two `tfmbot.py` seat processes per game and reads the final score. `tournament.py` is the CLI: run directory, resume, a single-threaded polling scheduler with the cost cap and parallelism, failure replacement, the report.

**Tech Stack:** Python 3.12 standard library (subprocess, json, statistics); imports `tfm` and `tfmbot`.

**Spec:** `docs/superpowers/specs/2026-12-05-tournament-design.md`

## Global Constraints

- No automated test files (repo rule, CLAUDE.md). Each task's checks are smoke scripts under `/tmp/tfmbot/`, run with `.venv/bin/python`, printing `OK` lines or raising.
- Standard library only; no new dependency.
- Local server only (`config.json` base_url `http://localhost:8080`), started with `HOST=localhost npm start` in `upstream/`.
- Configurations may not set `--player-id`, `--log` or `--max-cost`.
- The run directory `tournaments/<A>-vs-<B>/` is git-ignored (already in `.gitignore`).
- `--max-cost` covers the whole run directory across resumes; never start a game that could cross it (`spent + 2 × seat-cost × (in-flight + 1) > max-cost` → don't start).
- `--deals N` = target complete pairs; at most N failed pairs replaced per launch.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A seat process that hangs (server waiting on it forever) → killed at `--game-timeout`, both seats killed, game recorded as `timeout` naming the seat(s) still running.
2. Rerun after Ctrl-C with games in flight → the half-played pair's records are absent or incomplete; it is not counted and a new deal replaces it; orphan seat processes from the killed launch are not the harness's problem but the report must not count their games.
3. Cost cap with a resumed directory that already spent near the cap → no game starts; message says spent/cap and how to raise it; exit 1.
4. A vs A (same config both sides) → report works, names sides "A" and "B" internally so labels don't collide.
5. Clone whose corporation offers differ from the original (server change) → pair fails with `clone-mismatch` before any bot runs, not silently played.

---

### Task 1: Statistics and report (`bot/stats.py`)

**Files:**
- Create: `bot/stats.py`
- Smoke: `/tmp/tfmbot/stats_smoke.py`

**Interfaces:**
- Consumes: game records (shape below).
- Produces:
  - `pairs(records) -> (complete: dict[int, list[dict]], incomplete: dict[int, list[dict]])` keyed by `deal`; a pair is complete when it has records for game 1 and game 2 and neither has `failure`.
  - `summarize(records) -> dict` with keys `pairs_complete`, `pairs_incomplete`, `games` ({"A": wins, "B": wins, "tie": n}), `pair_wins` ({"A","B","tie"}), `mean_pair_diff`, `ci_pair` (lo, hi) or None when fewer than 2 pairs, `mean_game_diff`, `ci_game`, `failures` ({"A": n, "B": n, "both": n} counting failed games by blamed side), `failure_reasons` (list of `"deal D game G: reason"`), `uneven_failures` (bool), `cost` ({"total", "A", "B", "per_game"}).
  - `format_report(summary, a_name, b_name) -> str`.

Game record (written by Task 2, one JSONL line per finished or failed game):
```json
{"deal": 0, "game": 1, "game_id": "g…", "orig_id": "g…",
 "seats": [{"side": "A", "config": "sonnet", "color": "red", "player_id": "p…",
            "exit": 0, "vp": 80, "tr": 50, "mc": 12, "cost": 0.31}, {…"side": "B"…}],
 "winner": "A" | "B" | "tie" | null, "wall_s": 240.0, "failure": null | "reason",
 "blame": [] | ["A"] | ["B"] | ["A","B"]}
```
Side "A" is always the `--a` configuration, regardless of seat.

- [ ] **Step 1: Write the smoke script** `/tmp/tfmbot/stats_smoke.py` building synthetic records:
  - Deals 0–2 complete with paired diffs (A−B summed over both games) of +10, +20, +30 → `mean_pair_diff == 20`, `mean_game_diff == 10`, `ci_pair` = 20 ± t(0.975, df=2)=4.303 × 10/√3 → (−4.84, 44.84) to 2 dp.
  - Deal 3 with game 2 failed, `blame ["B"]` → `pairs_incomplete == 1`, `failures == {"A":0,"B":1,"both":0}`, deal 3's game 1 not in `games`.
  - Uneven rule: A 0 / B 1 → `uneven_failures False` (needs ≥2); A 0 / B 2 → True; A 2 / B 3 → False (3 ≤ 1.5×2); A 2 / B 4 → True.
  - One complete pair only → `ci_pair is None`, report says "need 2+ pairs for an interval".
  - Report contains both config names, `"no detectable difference"` when the interval spans 0.
- [ ] **Step 2: Run it** — `.venv/bin/python /tmp/tfmbot/stats_smoke.py` → fails with `ModuleNotFoundError: bot.stats`.
- [ ] **Step 3: Implement `bot/stats.py`.** t quantiles: a dict for df 1–30 at 0.975 (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042), 1.96 above 30. Use `statistics.stdev`. Uneven: `max ≥ 2 and max > 1.5 × min`. Cost sums seat `cost` over all records (complete or not).
- [ ] **Step 4: Run it** → all `OK`.
- [ ] **Step 5: Commit** `bot/stats.py` — "Add tournament statistics and report".

### Task 2: Configurations, game pairs and one game (`bot/match.py`)

**Files:**
- Create: `bot/match.py`, `tournament-configs.json`
- Modify: `tfmbot.py` only if needed to import `prior_spend` (it is already a module function; no change expected)
- Smoke: `/tmp/tfmbot/match_smoke.py`

**Interfaces:**
- Consumes: `tfm.cmd_create(args) -> game dict` (prints; `sys.exit` on failure → catch `SystemExit`, re-raise as `MatchError`), `tfm.fetch`/`get_player` with `tfm._PLAYER_ID`, `tfmbot.prior_spend(path) -> float`.
- Produces:
  - `MatchError(Exception)`.
  - `FORBIDDEN = {"--player-id", "--log", "--max-cost"}`; `load_configs(path) -> dict[str, list[str]]` raising `MatchError` for bad JSON, non-list values, non-string items, or a forbidden flag.
  - `create_pair() -> tuple[dict, dict]`: original via `cmd_create(["--players","2"])` (stdout suppressed), clone via `["--players","2","--set",f"clonedGamedId={orig['id']}"]`; then compares, per seat index, the corporation names in `waitingFor.options[0].cards` of original vs clone; on mismatch raises `MatchError("clone-mismatch: …")`. Each returned game dict has `id` and `players` (`[{id, color}]`, red first).
  - `class Game`: `Game(deal, number, game, orig_id, sides, configs, run_dir, seat_cost, python)` where `sides` is `["A","B"]` (game 1) or `["B","A"]` (game 2) by seat index; `start()` launches one `tfmbot.py` per seat with `[python, ROOT/"tfmbot.py", "--player-id", pid, "--log", run_dir/f"{game_id}-{color}.jsonl", "--max-cost", str(seat_cost), *configs[config_name]]`, stdout+stderr to `run_dir/f"{game_id}-{color}.out"`; `poll(now) -> bool` true when both exited; `kill()`; `spend() -> float` (sum of `prior_spend` over its two seat logs); `record(timed_out=False) -> dict` building the Task 1 record: reads `/api/player` for seat 1's id, takes each player's `victoryPointsBreakdown.total`, `terraformRating`, `megacredits` by color; `failure` is `"timeout: <sides still running>"`, `"exit <code> (<side>)"` for any non-zero exit, or `"not ended"` if phase ≠ `end`; `blame` lists the sides at fault (`not ended` with both exits 0 blames neither: `[]`); winner by VP then MC, else `"tie"`; `null` when failed.
  - `tournament-configs.json`: `{"sonnet": [], "haiku-only": ["--strong","claude-haiku-5-5"], "random": ["--chooser","random"], "first": ["--chooser","first"]}`.

- [ ] **Step 1: Write the smoke script** `/tmp/tfmbot/match_smoke.py` (needs the local server):
  - `load_configs` on the repo file returns the four names; on a temp file containing `{"x": ["--log","a"]}` raises `MatchError` mentioning `--log`; on `{"x": "--chooser"}` raises.
  - `create_pair()` returns two games with different ids, two players each, colors `red`,`green`.
  - One `Game` of `random` (A) vs `first` (B) with `seat_cost 0`, polled every 2 s to completion, gives a record with `failure None`, both exits 0, integer VPs, winner in {"A","B","tie"}, `seats[0]["side"] == "A"`.
  - A second `Game` started then `kill()`ed after 5 s, `record(timed_out=True)` → `failure` starts `"timeout"`, `blame == ["A","B"]`, `winner None`.
- [ ] **Step 2: Run it** → fails with `ModuleNotFoundError: bot.match`.
- [ ] **Step 3: Implement `bot/match.py` and `tournament-configs.json`.**
- [ ] **Step 4: Run it** → all `OK` (allow ~5 min for the full random game).
- [ ] **Step 5: Commit** — "Add tournament game pairs and seat runner".

### Task 3: The CLI and scheduler (`tournament.py`), docs

**Files:**
- Create: `tournament.py`
- Modify: `CLAUDE.md` (new "Run a tournament" section, ≤ 15 lines; file stays under 200 lines), `README.md` (one sentence under "Play against a bot")
- Smoke: `/tmp/tfmbot/tourney_smoke.sh`

**Interfaces:**
- Consumes: Task 1 `summarize`, `format_report`, `pairs`; Task 2 `load_configs`, `create_pair`, `Game`, `MatchError`.
- Produces: `tournament.py --a NAME --b NAME --deals N [--parallel 4] [--max-cost 30] [--seat-cost 3] [--out DIR] [--game-timeout 3600] [--configs tournament-configs.json] [--report-only]`. Default `--out` is `tournaments/<A>-vs-<B>`. Exit 0 when N complete pairs exist; 1 when stopped early (cap, failure limit, config error).

Scheduler (single thread, poll every 2 s):
```
records = load results.jsonl; complete = pairs(records)[0]
next_deal = 1 + max deal seen (0 if none); failed_this_launch = 0
queue = []           # Games created but not started
running = []
while len(complete) < N:
    finalize finished/timed-out running games -> append record (flush) ; when both games of a deal are recorded, update complete or failed_this_launch
    if failed_this_launch > N: stop "too many failed pairs"
    need_pairs = N - len(complete) - pairs_in_flight
    if not queue and need_pairs > 0: create_pair() -> queue both Games of deal next_deal (MatchError -> record both games failed with blame [], count a failed pair)
    while queue and len(running) < parallel and cap_ok(): start queue.pop(0)
    if queue/need and not running and not cap_ok(): stop "cost cap"
on stop or finish: print format_report(summarize(records))
```
`cap_ok()`: `spent_in_dir + 2 × seat_cost × (len(running) + 1) ≤ max_cost`, where `spent_in_dir` sums `prior_spend` over every `*.jsonl` in the run dir except `results.jsonl`. Configs whose flags include `--chooser random|first` on both sides count worst case 0 (spend is 0 for them).
Ctrl-C: kill running seats, record each running game with `failure "interrupted"`, `blame []`, print the report, exit 1.

- [ ] **Step 1: Write the smoke script** `/tmp/tfmbot/tourney_smoke.sh`:
  1. `tournament.py --a random --b first --deals 2 --out /tmp/tfmbot/T1` → exit 0, report shows `pairs complete: 2`, `results.jsonl` has 4 lines.
  2. Resume: rerun the same command with `--deals 3` → plays exactly one more deal (results.jsonl grows to 6 lines, deal indices 0,1,2).
  3. `--report-only` on T1 → prints the report without creating games (server log shows no new game).
  4. Cap: `--a sonnet --b sonnet --deals 1 --max-cost 1 --seat-cost 3 --out /tmp/tfmbot/T2` → exit 1, message names spent $0.00 / cap $1.00 and `--max-cost`, no `.out` files created.
  5. Interrupt: start `--a random --b random --deals 3 --out /tmp/tfmbot/T3`, send SIGINT after 20 s → exit 1, no tfmbot processes left (`pgrep -f T3` empty); rerun → completes 3 pairs, the interrupted deal counted as incomplete, not complete.
  6. A vs A: `--a random --b random --deals 1 --out /tmp/tfmbot/T4` → exit 0.
- [ ] **Step 2: Run it** → fails at item 1 (`tournament.py` missing).
- [ ] **Step 3: Implement `tournament.py`**, then the CLAUDE.md section (command, configs file, run dir, cap semantics, resume, reading the report) and the README sentence.
- [ ] **Step 4: Run it** → every item passes.
- [ ] **Step 5: Null check (costs money, ~$3):** `tournament.py --a sonnet --b sonnet --deals 2 --max-cost 6 --seat-cost 1.5` → exit 0; note the per-game VP spread in the ledger.
- [ ] **Step 6: Commit** — "Add tournament CLI and docs".
