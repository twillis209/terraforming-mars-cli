# Headless bot driver: design

Date: 2026-12-05
Status: approved 2026-12-05

## Intent

Give the user an AI opponent they can play against in the browser. The bot
holds one seat in a game on the local server and plays every decision of the
whole game on its own, without a chat session in the loop.

Today an agent drives `tfm.py` by hand, through many CLI turns per move. That
is slow and expensive, and it needs someone watching. The driver replaces that
loop with one structured model call per decision. Later work (computed
evaluation aids, a per-game plan file, strength tournaments) builds on it.

## Goals

- Play a full 2-player base game (Tharsis, no expansions) from corporation
  choice to final scoring, unattended, without stalling.
- Never send a malformed response for a prompt type the driver handles. The
  model chooses only from the legal choices the server listed.
- Tiered models: a strong model for strategic decisions, a cheap model for
  routine ones, and code for trivial or forced ones.
- Each decision is visible: a one-line console trace while the game runs, and
  a full log file afterwards (prompt type, model, choice, short reason,
  tokens, estimated cost).
- Two bots can play each other, one process per seat, so later strength work
  needs no new plumbing.

## Non-goals (for this piece of work)

- Playing strength beyond what the model manages from the game state. Computed
  evaluation aids (card value, game-length estimates, milestone races) come
  next, as a separate design.
- Full expansion coverage. Prompt types that don't occur in the base game use
  the generic fallback (below) instead of a dedicated handler.
- A per-game strategy memory, lookahead, or a tournament harness.
- Any change to the game server.

## Anti-goals (failure even if it technically works)

- **Silent stalls.** The game sits waiting on the bot and nothing says why.
  Every unrecoverable state must print a clear message and exit non-zero.
- **Runaway spend.** A rejection or retry loop that keeps calling the model.
  Retries are capped per decision, and a per-game cost cap stops the bot.
- **Cheating.** The bot uses only its own player ID and sees only what that
  seat would see in the browser.
- **Breaking the existing CLI.** `tfm.py` keeps working as before for
  agent-driven play.

## Constraints

- Python 3.12. New dependency: the `anthropic` SDK. Everything else stays
  standard library, like `tfm.py`.
- Reuse `tfm.py` by importing it. It is import-safe (`main()` sits behind
  `__name__ == "__main__"`). Use its fetch (`get_player`, `fetch`), its
  rendering (status, hand, `render_option`, `format_log_entry`) and its
  payment-key handling (`PAYMENT_KEYS`, `pay()` in `cmd_do`). Small refactors in `tfm.py` are fine where a function
  currently prints or calls `sys.exit` and the driver needs a return value
  (`post_move` is the main case). CLI behaviour must not change.
- Repo rule: no automated test files. Verify with focused smoke runs against
  the local server (see Verification).
- Server prompt and response shapes are defined in
  `upstream/src/common/models/PlayerInputModel.ts` and
  `upstream/src/common/inputs/InputResponse.ts`. Check them there, not from
  memory.
- Models: strong = `claude-sonnet-5-5` to begin with (the user's choice;
  `claude-opus-5-5` is the obvious upgrade once logs show where it would
  help), cheap = `claude-haiku-5-5`. Both overridable by flags. Use structured outputs (`output_config.format` with a
  JSON schema) so each answer is valid JSON drawn from an enum of the legal
  choices. Forced `tool_choice` is unavailable on these models, so don't use
  tool calls for this.

## Approaches considered

**A. Driver walks the prompt tree; the model picks from lists (chosen).** The
driver breaks the server's nested prompt into single questions ("pick one of
these 6", "pick 0–3 of these 10 cards", "pick a space from this list"), asks
the model each one with the answer restricted to the legal choices, and builds
the response JSON itself. This needs a handler per prompt type. In return,
illegal or malformed moves are impossible for handled types, and routing
between models is easy because each question's type is known.

**B. Model writes `do` commands.** The model reads the CLI's text summaries
and replies with something like `do play Lichen mc=7`, and the driver runs it.
Quicker to build, but it produces more rejections and retries (payments
especially), and `do` doesn't cover every prompt type. Kept only as the basis
of the fallback for unhandled types.

**C. Headless Claude Code agent driving the CLI.** This is today's setup run
headless. Rejected: it keeps the slowness and cost the driver exists to remove.

The user chose A, with a B-style fallback so that full prompt-type coverage
isn't needed before the first complete game.

## Design

### Entry point and main loop

New file `tfmbot.py` at the repo root:

```
python3 tfmbot.py --player-id p... [--strong MODEL] [--cheap MODEL]
                  [--max-cost USD] [--dry-run] [--log FILE]
```

Loop:
1. Wait until this seat has a required input or the game has ended. Poll
   `/api/waitingfor` at a modest interval, reusing `watch`'s logic where
   practical.
2. Fetch the player view (`get_player`). If the game has ended, print the
   final scores and exit 0.
3. Resolve the pending prompt into an `InputResponse` (below).
4. Submit it. On success, go to 1. On rejection, see Errors.

`--dry-run` resolves the current prompt, prints the response it would send,
and exits without submitting.

### Resolving a prompt

A recursive resolver walks the prompt model and returns the matching response
JSON:

| Prompt type | How it's resolved |
|---|---|
| `or` | Model picks one option (by index, shown by title plus a short description of what it leads to); then recurse into it. |
| `and` | Recurse into each sub-prompt in order. |
| `initialCards` | One strong-model call deciding corporation, preludes (if any) and which project cards to buy together, so the choices are coherent. |
| `card` | Model picks between `min` and `max` of the listed cards (enum array with length bounds). |
| `projectCard` | Model picks the card; payment is computed in code. |
| `payment` | Code, using the fixed payment rule below. |
| `space` | Model picks from the listed spaces, given each space's bonus and adjacency summary. |
| `amount` | Model picks an integer in `[min, max]`. |
| `option` | No choice; respond directly. |
| `player`, `resource`, `colony`, `party`, `delegate`, `globalEvent` | Model picks one from the listed values. |
| anything else | Generic fallback (below). |

Code makes the decision, with no model call, when:
- there is exactly one legal choice
- the prompt is a payment, or a card play needs a payment (fixed rule below)
- `min == max` equals the number of listed cards (select all)

### Payment rule (builder's call)

`tfm.py` has no payment optimiser: `pay()` pays in MC unless told otherwise,
and exits when MC alone falls short. The driver needs new code for this, with
a fixed rule and no model call:

1. Use steel (building tags) or titanium (space tags) first, at the
   `steelValue`/`titaniumValue` the server reports, without overpaying by more
   than one unit's rounding.
2. Pay the rest in MC.
3. Use the other allowed resources (heat for Helion, plants, card resources
   such as microbes and floaters) only if MC falls short.

This plays reasonably but isn't optimal: it never saves titanium for a later
space card. A better rule, or letting the model choose when several mixes are
legal, is follow-up work once logs show it matters.

### Model routing

A small routing function chooses the strong or cheap model from the prompt
type and context:
- **Strong:** initial cards; buying cards in research; draft picks; the
  top-level action menu of a turn (the `or` listing play card, standard
  projects, actions, pass); choosing which project card to play.
- **Cheap:** everything else (spaces, amounts, which card receives a resource,
  sub-choices inside an effect).

Effort: strong at `medium`, cheap at `low`. Both models and efforts can be
changed by flag or constant, so routing can be tuned once logs show where it
helps.

### What the model sees

- **System prompt (stable, cached):** role, a compact rules summary, general
  strategy guidance, and the answer format. Kept byte-identical across calls
  so prompt caching works.
- **Per-decision user message:** a compact game state built from `tfm.py`'s
  renderers (generation, globals, own resources and production, tags, hand,
  played cards, opponents' public state, milestones and awards); the last few
  log entries; the question; and the legal choices, with card rules from
  `cards.json` for any card named in the choices.
- **Answer schema:** `{"choice": <enum of legal ids> | [array of them],
  "reason": <short string>}`. `reason` goes to the logs only.
- **What the schema enforces:** structured outputs enforce the enum, so the
  model can only name listed choices. Numeric ranges (`amount` min/max) and
  array lengths (`card` min/max) are not reliably enforced by the API. The
  driver checks them locally and retries once with the problem stated, before
  falling back to the rejection path.

Each decision is a fresh call. There is no conversation history across
decisions in this version.

### Errors and retries

- **Server rejects a move:** refresh the state. If the same prompt is still
  pending, ask again with the rejection message added, at most 2 retries. Then
  stop with a clear message and exit non-zero.
- **Unknown outcome** (transport failure on submit): refresh before deciding
  anything. Never resubmit blindly. This mirrors the CLI's existing rule.
- **API errors:** the SDK's built-in retries. After those, stop with a clear
  message.
- **Model refusal or unparseable output:** one retry, then stop.
- **Cost cap:** track estimated spend from `usage` and model prices. The
  cap applies per bot process (one seat). On start, the bot adds up the spend
  already in that seat's log file, so restarting mid-game doesn't reset it.
  Exceeding `--max-cost` stops the bot with a message. The default of $10 is
  the builder's call; revisit it after the first games.

### Generic fallback for unhandled prompt types

Show the model the raw prompt JSON together with the response type definition
for that prompt, taken from `InputResponse.ts`, and ask it for the response
JSON directly. Validate the JSON locally as well as possible, submit it, and
retry on rejection under the same caps. Every use of the fallback is logged
loudly. Each one shows a handler worth writing.

### Logging

- **Console:** one line per decision, e.g.
  `gen 3 | action menu | sonnet | play card: Lichen | "cheap plant engine early"`.
- **File:** one JSON line per decision, holding the prompt path and type, the
  model, the legal choices, the choice, the reason, token usage, the cost
  estimate, retries, and any fallback use. The default path is
  `logs/<game-id>-<color>.jsonl`, gitignored.

### Verification

There is no test suite, by repo rule. Instead:
1. `--dry-run` against prompts from fresh local games: initial cards, an
   action menu, a placement, a payment.
2. A full bot-against-bot game on the local server (two processes, base
   game), finishing without manual help. Record the decision count, model
   split, fallback uses, rejections, wall time and estimated cost.
3. A short game where the user plays one seat in the browser against one bot.

## Left to the builder

- The exact prompt wording and rules summary.
- The exact routing rules for telling the top-level action menu apart from
  nested `or` prompts (likely the prompt title or its nesting depth).
- How much board detail to include for `space` prompts.
- Small `tfm.py` refactors that return values where functions currently print.
- Whether to also cover the Prelude expansion's prompts in this version. They
  are mostly `card` and `or`, so they may work without extra code.
