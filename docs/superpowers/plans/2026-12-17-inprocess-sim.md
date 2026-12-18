# In-process Simulator and Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Drive the upstream engine in-process for fast playouts, build flat and UCT search on it, and let `tfmbot.py` use it on the real server.

**Architecture:** CommonJS modules in `sim/` that `require` from `upstream/build` behind a no-op database stub. An arena plays whole games in worker threads; a line-oriented server process answers `tfmbot.py`.

**Tech Stack:** Node 22+ (the launchd server's Node 26), no new dependencies; Python side unchanged apart from one chooser.

**Spec:** `docs/superpowers/specs/2026-12-17-inprocess-sim-design.md`

## Global Constraints

- Nothing under `upstream/` is edited. Neither server's database is written by `sim/`.
- No automated test files in the repo; smokes live in `/tmp/tfmbot/` (seed code: `/tmp/tfmbot/simspike/`).
- `Database.instance` is stubbed before any other upstream module is loaded.
- Run with `TFM_NODE` if set, else the launchd agent's node; refuse Node < 22.
- Never `rm -rf`. Commit only when the user asks; no pushes.
- `CLAUDE.md` stays under 200 lines.
- No paid runs without the user's word.

## Review Focus

- A response the engine rejects mid-playout: the playout must fail visibly and be counted, not hang or be scored.
- A game that never ends (step limit): counted as failed, reported.
- A prompt type the policy does not know (base game only is supported): fail loudly with the type and title.
- Worker thread crash: the arena reports the lost games and still prints the rest.
- A save from a game with expansions: `serve.js` replies with an error, and `tfmbot.py` stops with the message.

---

### Task 1: Engine loader, replay smoke, benchmark

**Files:** create `sim/engine.js`, `sim/bench.js`.

**Interfaces:** Produces `load(save: object) -> Game`, `waiting(game) -> Player[]`, `apply(player, body) -> void` (throws on rejection), `scores(game) -> {color: vp}`, `newGame(seed: number) -> Game`.

- [ ] Smoke `/tmp/tfmbot/replay_smoke.sh`: replays `/tmp/tfmbot/simspike/rec{3,60,89,121}.json` through `sim/engine.js`; expect four `match: true`. Run first; expect module-not-found.
- [ ] Write `engine.js` from the spike's `replay.js`. Run the smoke; expect four matches.
- [ ] `sim/bench.js SAVE.json N [--policy random]`: playouts/s, clone ms, failures. Expect at least 60/s from `save60.json` with random moves.
- [ ] `newGame(seed)`: two players, Tharsis, base cards, no draft; same seed gives the same serialized start.

### Task 2: Moves and policies

**Files:** create `sim/moves.js`, `sim/policies.js`.

**Interfaces:** Consumes Task 1. Produces `respond(input, player, policy) -> body`, `candidates(player) -> [{label, body}]`, `policies.random(seed)`, `policies.rule(seed, epsilon = 0)`, each with `choose(question) -> answer`.

- [ ] Port `bot/rules.py` and `bot/payment.py`. Parity smoke: at 30 action-menu saves from tournament games, the Python rule player's response and the JS one's are the same body; list every difference.
- [ ] `bench.js --policy rule`: 500 playouts from `save60.json`, none failed; report playouts/s and mean end generation (expect about 10–11).
- [ ] Profile (`node --cpu-prof`) and fix the top items until the spec's target of 100/s per core is met, or record why not.

### Task 3: Arena

**Files:** create `sim/arena.js`.

**Interfaces:** Consumes Tasks 1–2. `node sim/arena.js --a NAME --b NAME --pairs N [--threads 8] [--seed S]`; players are named in a registry (`random`, `rule`, later `flat:N`, `uct:N`).

- [ ] Mirrored pairs: game 2 of a pair starts from game 1's serialized start with seats swapped.
- [ ] `rule` against `random`, 50 pairs: expect about +56 VP a game. `rule` against `rule`, 100 pairs: interval spans 0.
- [ ] Report format as `tournament.py` (VP difference per game, 95% interval, failures per side).

### Task 4: Flat rollout search

**Files:** create `sim/search.js`; modify `sim/arena.js` (registry).

**Interfaces:** `flat(game, player, {playouts, seed, policy}) -> {body, stats: [{label, mean, se, n}]}`.

- [ ] Smoke: at saves 60, 89 and 121, candidate means agree with the server-path figures in `2026-12-10-rule-search-design.md` within 2 SE.
- [ ] Arena: `flat:16` and `flat:64` against `rule`, 50 pairs each. Record in the spec. **Report to the user.**

### Task 5: UCT

**Files:** modify `sim/search.js`, `sim/arena.js`.

**Interfaces:** `uct(game, player, {budget, seed, c}) -> {body, stats}`; tree nodes are positions at an action menu of either player; edges are `candidates()` moves.

- [ ] Smoke: with budget equal to candidates × 1, picks are legal and the search returns; with one candidate it returns it without playouts.
- [ ] Arena: `uct:B` against `flat:N` at equal playout budgets, and against `rule`, 50 pairs each. Record in the spec. **Report to the user.**

### Task 6: Bridge to the real server

**Files:** create `sim/serve.js`, `bot/simchooser.py`; modify `tfmbot.py`, `tournament-configs.json`, `CLAUDE.md`.

**Interfaces:** stdin/stdout JSON lines as in the spec; `tfmbot.py --chooser sim --sim-player NAME`.

- [ ] Smoke: one game on the main server, `sim` (flat:16) against `rule`, created with `--set undoOption=true`; finishes, every body accepted.
- [ ] Configs `sim-flat`, `sim-uct`; two `CLAUDE.md` bullets.
- [ ] Stop. The match against `haiku-only` needs the user's word.
