# Headless Bot Driver Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tfmbot.py`, a program that plays one seat of a Terraforming Mars game on the local server from start to final scoring, with tiered Claude models choosing among the legal options.

**Architecture:** A main loop waits for the seat's turn, a recursive resolver turns the server's prompt tree into single questions, and a pluggable *chooser* answers each question. Choosers are: `first`, `random` (no API, used for free coverage runs and as a baseline), and `llm` (Claude with structured outputs). The resolver builds the response JSON, and `tfm.py` (imported) fetches state and submits moves.

**Tech Stack:** Python 3.12, standard library, `anthropic` SDK. Game server: local `upstream/` checkout on Node 26 (`nvm use 26 && HOST=localhost npm start` in `upstream/`).

**Spec:** `docs/superpowers/specs/2026-12-05-headless-driver-design.md`

## Global Constraints

- **No automated test files (repo rule in `CLAUDE.md`).** Every "test" step below is a smoke command run from the shell, using `python3 -c` assertions or `tfmbot.py` runs against the local server. Throwaway fixtures go in `/tmp/tfmbot/`, never in the repo.
- Standard library only, plus `anthropic`. Add `requirements.txt` containing `anthropic`.
- `tfm.py`'s CLI behaviour must not change. After any `tfm.py` edit, run `python3 tfm.py help` and one `create --dry-run` and check they behave as before.
- Models: strong = `claude-sonnet-5-5` at effort `medium`; cheap = `claude-haiku-5-5` at effort `low`. Flags: `--strong`, `--cheap`.
- Prices for cost estimates, in $ per 1M tokens (input/output): Sonnet 5.5 2.00/10.00, cache reads 0.10; Haiku 5.5 0.10/0.50. Cache reads for Haiku: use 0.1× input.
- `--max-cost` default `10` (USD) per bot process. Spend already recorded in that seat's log counts towards it.
- Log path default `logs/<gameId>-<color>.jsonl`; add `logs/` to `.gitignore`.
- The bot uses only its own player ID.
- A payment response must include **every** spendable key (the server's `isPayment` checks the key count). Reuse `tfm.fill_payments`.
- Server shapes: `upstream/src/common/models/PlayerInputModel.ts` (prompts), `upstream/src/common/inputs/InputResponse.ts` (responses).
- Exit codes: 0 = game over; 1 = unrecoverable (unhandled prompt with no fallback, retries exhausted, refusal); 2 = unknown submit outcome; 3 = cost cap reached.

## Review Focus

1. **Both seats prompted at once** (research buying, drafting, initial cards). Each bot must answer only its own prompt and never submit twice. Owned by Task 4's two-process random game.
2. **Titles that are message objects** (`{"message": ..., "data": [...]}`, not strings). Labels and logs must show the rendered text, never a dict repr. Owned by Task 3 (use `tfm.title_of`), checked in the Task 3 smoke.
3. **Payment when M€ alone is short or steel/titanium overshoots.** The rule must still produce a legal payment, or raise `PaymentError` when none exists (the resolver then fails loudly instead of submitting junk). Owned by Task 2.
4. **The server going away or the game ending mid-loop.** The bot exits with a clear message and a defined code, never spins. Owned by Task 3 (game end) and Task 6 (transport failures).
5. **`card` prompts with `min = 0`** (buying no cards, optional selections). The empty choice must be expressible and accepted. Owned by Task 3 (resolver) and Task 5 (schema allows an empty array).

---

### Task 1: Make submission usable from code

**Files:**
- Modify: `tfm.py` (`post_move`, around lines 1017–1070)
- Create: `requirements.txt`, `bot/__init__.py` (empty)
- Modify: `.gitignore` (add `logs/`)

**Interfaces:**
- Produces: `tfm.submit_response(body: dict, pre: dict | None = None) -> SubmitResult`, where `SubmitResult` is a `dataclass(status: Literal["accepted", "rejected", "unknown"], message: str, player: dict | None)`. It does what `post_move` does up to and including the HTTP POST and response decode, without printing or exiting. `player` is the decoded new player view on `accepted`, else `None`.
- `post_move` keeps its signature and output and is rewritten on top of `submit_response`.
- Set the seat for library use by assigning `tfm._PLAYER_ID = pid` (the existing `current_player_id()` reads it).

- [ ] **Step 1: Capture current CLI behaviour on a rejected move.** Create a local game (`python3 tfm.py create --players 2`), take seat 1's ID, and run `python3 tfm.py --player-id <p> submit '{"type":"option"}'`. Record the stdout and exit code (expect `REJECTED: ...`, exit 1).
- [ ] **Step 2: Implement `submit_response` and rewrite `post_move` on top of it.**
- [ ] **Step 3: Rerun Step 1's command.** Expected: identical output and exit code.
- [ ] **Step 4: Library smoke.** Run `python3 -c "import tfm; tfm._PLAYER_ID='<p>'; r=tfm.submit_response({'type':'option'}); assert r.status=='rejected' and r.message, r; print('ok')"`. Expected: `ok`.
- [ ] **Step 5: Commit** (`tfm.py`, `requirements.txt`, `bot/__init__.py`, `.gitignore`). Message: "Add submit_response for library use".

### Task 2: Payment rule

**Files:**
- Create: `bot/payment.py`

**Interfaces:**
- Produces: `choose_payment(amount: int, player: dict, can_use: dict[str, bool], card: dict | None = None) -> dict[str, int]`. `can_use` is the prompt's `paymentOptions` (for `projectCard`/`payment` prompts) or `standardProjectCanPayWith`. The result passes through `tfm.fill_payments`, so all keys are present. Raises `PaymentError(Exception)` when no legal payment covers `amount`.
- Rates: `steel` = `player["steelValue"]` (default 2), `titanium` = `player["titaniumValue"]` (default 3), `heat` 1, `plants` 3, card resources from `DEFAULT_PAYMENT_VALUES` in `upstream/src/common/inputs/Payment.ts`. Titanium on a non-space card follows the same `-1` adjustment as `pay()` in `tfm.cmd_do`.

Algorithm (from the spec):
1. Use steel (if `can_use["steel"]`) and/or titanium (if allowed) first: the most units that don't exceed `amount`, plus one more unit if that lets the rest be paid with no M€ while overpaying by less than one unit's value.
2. Pay the remainder in M€, up to `player["megaCredits"]`.
3. If M€ is short, add heat, then plants, then card resources, wherever allowed and available.
4. If still short, raise `PaymentError`.

- [ ] **Step 1: Write the smoke assertions** in `/tmp/tfmbot/pay_smoke.py`, using synthetic player dicts:
  - `amount=10, steel 3 (value 2), mc 20, steel allowed` → `steel 3, megacredits 4`
  - `amount=10, steel 5 (value 2), mc 0` → `steel 5, megacredits 0`
  - `amount=7, steel 4 (value 2), mc 0` → `steel 4, megacredits 0` (overpays by 1, allowed)
  - `amount=12, titanium 2 (value 3), space card, mc 6` → `titanium 2, megacredits 6`
  - `amount=8, mc 5, heat 10, heat allowed (Helion)` → `megacredits 5, heat 3`
  - `amount=8, mc 5, heat allowed but heat 0` → raises `PaymentError`
  - every result has all keys of `tfm.PAYMENT_KEYS`
- [ ] **Step 2: Run it.** `python3 /tmp/tfmbot/pay_smoke.py`. Expected: fails with an import error.
- [ ] **Step 3: Implement `bot/payment.py`.**
- [ ] **Step 4: Run it again.** Expected: `all payment checks passed`.
- [ ] **Step 5: Commit.** Message: "Add fixed payment rule for the bot".

### Task 3: Choosers, resolver core, and main loop

**Files:**
- Create: `bot/choosers.py`, `bot/resolve.py`, `tfmbot.py`

**Interfaces:**
- `bot/choosers.py`:
  - `Question = dataclass(kind: str, title: str, labels: list[str], min: int, max: int, tier: Literal["strong", "cheap"], context: str = "", detail: list[str] | None = None)`. `kind` is the prompt type, or `"or"`, or `"initialCards:<part>"`. `labels` are human-readable choices. `min`/`max` give how many indices to choose; single-choice is `min = max = 1`.
  - `Decision = dataclass(indices: list[int], reason: str = "", model: str = "code", input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0, cost: float = 0.0)`
  - `class Chooser(Protocol): def choose(self, q: Question) -> Decision`
  - `FirstChooser`: the first `q.min` indices (so `[0]` for a single choice, `[]` when `min = 0`).
  - `RandomChooser(seed: int | None)`: a random count in `[q.min, q.max]` of distinct indices.
  - `ChooserError(Exception)`: raised for refusals and exhausted retries.
- `bot/resolve.py`:
  - `resolve(node: dict, player: dict, chooser: Chooser, path: tuple[str, ...] = ()) -> tuple[dict, list[tuple[Question, Decision]]]`: returns the `InputResponse` dict and the decisions made, for logging.
  - `tier_for(node: dict, player: dict, path: tuple[str, ...]) -> Literal["strong", "cheap"]`. Strong when: `initialCards`; a `card` prompt where `tfm.is_research_purchase(node)` or the phase is drafting; the root `or` in phase `action`; a `projectCard` prompt. Otherwise cheap.
  - `class Unhandled(Exception)`: carries `node`.
  - Task 3 handles `or`, `and`, `option`, `card`, `initialCards`. Anything else raises `Unhandled`.
  - Code decides, with no chooser call (logged with `model="code"`), when there is one legal choice, or when `min == max == len(cards)`.
  - Labels: titles via `tfm.title_of`. Card labels are `name (cost N)` with `tfm.card_rules` text in `detail`. `or` labels are option titles, plus card names for nested card prompts.
- `tfmbot.py`:
  - Args: `--player-id` (required), `--chooser {llm,first,random}` (default `llm`), `--seed`, `--strong`, `--cheap`, `--max-cost`, `--dry-run`, `--log`, `--poll` (seconds, default 2).
  - `main() -> int`: the loop from the spec. Wait for `tfm.has_actionable_input(player)` or `phase == "end"`, polling `/api/waitingfor` the same way `tfm.cmd_watch` does (or plain `get_player` polling at `--poll` if that's simpler). Then `resolve`, then `submit_response` (unless `--dry-run`: print the JSON and return 0).
  - Per decision, write a console line `gen G | <title> | <model> | <label(s)> | "<reason>"` and a JSONL record `{ts, gen, path, kind, tier, model, labels, indices, reason, tokens..., cost, retries, fallback}`.
  - Game end: print final scores (reuse `tfm`'s status rendering) and return 0.
  - On `rejected` in this task: print the message and return 1. Retries come in Task 6.

- [ ] **Step 1: Dry-run smoke on fresh prompts.** Create a local game. Run `python3 tfmbot.py --player-id <p1> --chooser first --dry-run`. Expected: a valid `initialCards` response JSON printed, one console line per sub-decision, exit 0.
- [ ] **Step 2: Implement the three files.**
- [ ] **Step 3: Rerun Step 1.** Expected as stated. Then run without `--dry-run` for both seats (two shell commands, `--chooser random --seed 1` and `--seed 2`), each in the background. Expected: both get past initial cards into generation 1's action phase. They may stop with `Unhandled` on a later prompt type; that's acceptable until Task 4.
- [ ] **Step 4: Review Focus checks.** (a) `grep -c "{'message'" logs/*.jsonl` returns 0, so no dict titles leaked. (b) Run `python3 -c` on a `card` node with `min 0` through `resolve` with a stub chooser returning `[]`. Expected: `{"type":"card","cards":[]}`.
- [ ] **Step 5: Commit.** Message: "Add bot resolver core, choosers and main loop".

### Task 4: Remaining prompt types and a full random game

**Files:**
- Modify: `bot/resolve.py`

**Interfaces:**
- Consumes: `choose_payment` (Task 2); `Question`/`Decision`/`Chooser`, `Unhandled` (Task 3).
- Adds handlers:
  - `projectCard`: choose the card (strong tier), then `choose_payment(card["calculatedCost"], player, node["paymentOptions"], card)`.
  - `payment`: `choose_payment(node["amount"], player, node["paymentOptions"])`.
  - `space`: labels `"<id> <bonus codes> adj:<summary>"` using `tfm`'s space and board helpers (`SPACE_BONUS`).
  - `amount`: labels are the integers `min..max`. If the range has more than 50 values, offer `min`, `max` and up to 18 evenly spaced values between them.
  - `player`, `colony`, `party`, `delegate`, `globalEvent`, `resource`: pick one from the listed values.
  - `productionToLose`, `resources`: build `units` in code. Spread the required count over the allowed or available units, highest stock first. No chooser call.
- `PaymentError` from a payment inside an `or` branch: re-ask that `or` with the branch removed, once. If it happens at root level, raise `ChooserError`.

- [ ] **Step 1: Full random game, two processes.** Create a local game. Run `tfmbot.py --chooser random --seed 1` and `--seed 2` for the two seats, in the background. Expected: both exit 0 at game end, and the logs contain no `Unhandled`.
- [ ] **Step 2: Implement the handlers.**
- [ ] **Step 3: Rerun Step 1** with seeds 1/2 and 3/4. Expected: both games finish. Record the decision count per seat and any `Unhandled` kinds (expected: none in the base game). If a kind appears, add its handler and rerun.
- [ ] **Step 4: Review Focus 1 check.** Check the server log `/tmp/tfm-server.log` for errors during those games. Check that no decision record is duplicated for the same `path` within one generation's research phase.
- [ ] **Step 5: Commit.** Message: "Handle all base-game prompt types; random self-play completes".

### Task 5: LLM chooser and game context

**Files:**
- Create: `bot/context.py`, `bot/llm.py`
- Modify: `tfmbot.py` (wire `--chooser llm`)

**Interfaces:**
- `bot/context.py`: `game_summary(player: dict) -> str`. A compact text of generation, phase, global parameters, own resources and production, tags, hand (names and costs), played cards, opponents' public state (TR, resources and production, tags, played card names), milestones and awards, and the last 8 log entries. Reuse `tfm`'s rendering helpers. Keep it under about 3k tokens for a mid-game state.
- `bot/llm.py`:
  - `SYSTEM_PROMPT: str`, a constant (rules summary, strategy guidance, answer format), byte-stable across calls and sent with `cache_control: {"type": "ephemeral"}`. The wording is the builder's call. It must say that `reason` is one short sentence.
  - `class LLMChooser` with `__init__(self, strong: str, cheap: str, max_cost: float, prior_spend: float = 0.0)` and `choose(self, q: Question) -> Decision`.
  - Request: `client.messages.create(model=..., max_tokens=2000, system=[...], messages=[{"role":"user","content": q.context + question text + numbered labels/detail}], output_config={"effort": ..., "format": {"type": "json_schema", "schema": S}})`. Parse the first text block with `json.loads`.
  - Schema `S`, one of two shapes, so few distinct schemas exist (each new schema compiles once and is cached): single choice is `{"choice": {"type":"integer","enum":[0..n-1]}, "reason": {"type":"string"}}`; multi is `{"choices": {"type":"array","items":{"type":"integer","enum":[0..n-1]}}, "reason": ...}`. Both are `additionalProperties: false` with all keys required.
  - Local validation: distinct indices, count within `[min, max]`. On failure, retry once with the problem stated, then raise `ChooserError`.
  - `stop_reason == "refusal"` or `"max_tokens"`: one retry, then `ChooserError`.
  - Cost: from `usage` and the Global Constraints prices; accumulate `self.spent`. Raise `CostCapReached(Exception)` before a call if `self.spent >= max_cost`.
  - Effort: `medium` for the strong tier, `low` for the cheap tier.
- `tfmbot.py`: on start, sum `cost` over the existing log file into `prior_spend`. `CostCapReached` gives exit 3.

- [ ] **Step 1: Dry-run smoke (spends cents).** Create a local game. Run `python3 tfmbot.py --player-id <p1> --dry-run` (llm chooser). Expected: a valid `initialCards` response, strong model on the joint decision, sensible `reason`s, a cost line of about $0.05 or less.
- [ ] **Step 2: Implement `context.py` and `llm.py`, and wire them in.**
- [ ] **Step 3: Rerun Step 1.** Expected as stated. Then run the same command again within 5 minutes and check `cache_read_input_tokens > 0` in the log. If it's 0, the system prompt is too short to cache or isn't stable; fix that.
- [ ] **Step 4: Review Focus 5 check.** In a research phase, dry-run and confirm that an empty `choices` array is accepted by the schema and the local validation when `min = 0`. Either make the model choose none via a prompt nudge, or check `S` and the validator directly with `python3 -c`.
- [ ] **Step 5: Commit.** Message: "Add LLM chooser with tiered models and cost tracking".

### Task 6: Rejections, unknown outcomes, and the generic fallback

**Files:**
- Modify: `tfmbot.py`, `bot/resolve.py`, `bot/llm.py`

**Interfaces:**
- `bot/llm.py`: `LLMChooser.raw_response(node: dict, player: dict, error: str | None = None) -> tuple[dict, Decision]`. Sends the prompt node JSON, the matching `*Response` interface text cut from `upstream/src/common/inputs/InputResponse.ts` (keyed by `type`), and `game_summary`. Asks for the response JSON with output format `{"response": {"type": "string"}, "reason": ...}` and parses `response` as JSON. Strong tier.
- `resolve()`: on `Unhandled`, if `chooser` has `raw_response`, use it and log `fallback: true` with the node type. Otherwise re-raise.
- Main loop:
  - `rejected`: refetch. If `waitingFor` is unchanged (same JSON), resolve again with the rejection text appended to the next question's `context` (`Question.context` gains `"Previous attempt was rejected: <msg>"`). At most 2 retries per prompt, then exit 1.
  - `unknown`: refetch. If `waitingFor` changed, carry on. If unchanged, submit again once. If still `unknown`, exit 2.
  - Transport errors while waiting (server down): retry with backoff for up to 60 s, then exit 1 with `server unreachable`.

- [ ] **Step 1: Rejection smoke.** With `--chooser first`, temporarily make `choose_payment` short M€ by 1 for one call (a local, uncommitted edit, reverted afterwards), and play into a card purchase. Expected: one `REJECTED` logged, one retry, then exit 1 after 2 retries with a clear message. Revert the edit.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Rerun Step 1.** Expected as stated.
- [ ] **Step 4: Review Focus 4 check.** Start a bot, stop the server (kill the background `npm start`), wait. Expected: the bot exits 1 within about 60 s, saying `server unreachable`. Restart the server with `HOST=localhost npm start` in `upstream/`.
- [ ] **Step 5: Fallback smoke.** With `--dry-run`, call `raw_response` on a prompt type the resolver handles (e.g. `amount`). Expected: valid JSON for that type. This checks the plumbing without needing an unhandled type.
- [ ] **Step 6: Commit.** Message: "Retry rejected moves, handle unknown outcomes, add raw fallback".

### Task 7: Documentation and full verification

**Files:**
- Modify: `CLAUDE.md` (new short section, "Run the headless bot"), `README.md` (one usage paragraph)

- [ ] **Step 1: Full game, LLM bot against random bot.** Create a local game. Run seat 1 with `tfmbot.py` (llm, `--max-cost 10`) and seat 2 with `--chooser random --seed 5`, both in the background. Expected: both exit 0. Record decision count, model split (strong / cheap / code), fallback uses, rejections, wall time, total cost, and final scores. The LLM bot should win clearly.
- [ ] **Step 2: Write the docs.** `CLAUDE.md`: how to start the bot (flags, logs, exit codes, the cost cap, the requirement for a local server). `README.md`: one paragraph of user-facing usage, "play against the bot", with the `create` + `tfmbot.py` commands.
- [ ] **Step 3: Check the docs.** `CLAUDE.md` stays under 200 lines (`wc -l CLAUDE.md`), and every command in them runs.
- [ ] **Step 4: Commit.** Message: "Document the headless bot".
- [ ] **Step 5: Report** Step 1's numbers to the user. A browser game against the user (spec verification 3) is theirs to run.
