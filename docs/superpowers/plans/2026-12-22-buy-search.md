# Buying Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Choose research buys, corporation and opening hand by fair playouts, in the arena and on a real server.

**Architecture:** `sim/buy.js` samples card sets, plays each out on fair copies and fits per-card values. `sim/players.js` wraps any player with it; `sim/serve.js` and `bot/simchooser.py` expose it to `tfmbot.py`.

**Tech Stack:** CommonJS on Node 22+, Python 3, no new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-22-buy-search-design.md`

## Global Constraints

- Base game, two players. Nothing under `upstream/` is edited.
- No automated test files (repo rule): checks are smoke scripts in `/tmp/tfmbot/`.
- No paid match without the user's word. `CLAUDE.md` stays under 200 lines.

## Review Focus

- The opponent has already picked or bought: the copy must hide what they chose. (Task 1)
- The save does not reproduce the real offer: refuse, fall back to rule, log it. (Task 2)
- Fewer than four cards affordable: only legal sets are tried. (Task 1)
- A playout never ends: it is dropped and counted, never fatal. (Task 1)
- A buy prompt outside the research phase (from a card action): left to the inner player. (Task 1)

### Task 1: `sim/buy.js` and the arena players

**Interfaces, produces:**
- `kindOf(model, phase) -> 'research' | 'opening' | undefined`
- `fairCopy(text, color, {offer, hidden}, seed) -> Game`
- `choose({text, color, model, phase, hidden, oppDone, seed, playouts, policy}) -> {body, stats, playouts, failed}`
- player suffixes `+buy[:N]` and `+buyall[:N]` in `players.make`

- [ ] Smoke `/tmp/tfmbot/buy_smoke.js`: over several games and both seats, the copy's offer equals the real one; permuting the hidden cards leaves `choose` unchanged; card multiset conserved.
- [ ] Implement; smoke passes; find the cause of the step-limit failures.
- [ ] Arena, 50 pairs each: `learned+buyall` v `learned`, `learned+buyall` v `learned+buy`, `fairflat:16+buyall` v `fairflat:16`.
- [ ] Commit.

### Task 2: the bridge

**Interfaces, consumes:** `buy.choose`, `buy.handles`. The request gains `offer` (card names) at a buy prompt.

- [ ] `serve.js` answers buy prompts for `+buy`/`+buyall` players and errors when the reloaded offer differs from `offer`.
- [ ] `SimChooser.decide` sends buy prompts when the player name has the suffix, and logs like a menu search.
- [ ] Free server match `learned+buyall` v `rule`, 8 pairs: no errors in the log.
- [ ] Configs `sim-learned-buyall`, `sim-fairflat-buyall`; `CLAUDE.md` line; commit.
