"""Claude-backed chooser: one structured call per question, tiered models.

Answers are indices into the listed choices, constrained by a JSON-schema enum
(structured outputs), so the model can only name a listed choice. Count bounds
are checked locally (the API doesn't enforce array lengths).
"""
import json
import re
from pathlib import Path

import anthropic

from bot.choosers import ChooserError, Decision, Question
from bot.context import game_summary

# $ per 1M tokens: (input, output, cache read). Cache writes bill at 1.25x input.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
EFFORT = {"strong": "medium", "cheap": "low"}
MAX_TOKENS = {"strong": 8000, "cheap": 2000}
# Server-side refusal fallback (opt-in beta); not available for Haiku.
FALLBACK_MODELS = {m for m in PRICES if not m.startswith("claude-haiku")}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

DEFAULT_PROMPT = """\
You are playing the board game Terraforming Mars as one seat in a 2-player game \
(Tharsis board, base game), against another player. Your goal is to finish with \
more victory points (VP) than your opponent.

How the game works, briefly:
- Each generation: research phase (buy up to 4 dealt cards at 3 MC each), then \
action phase (players alternate taking 1-2 actions until all pass), then production \
(energy turns into heat; every resource is produced; MC income = TR + MC production).
- Three global parameters: temperature (-30 to +8 C, 2 degrees per step), oxygen \
(0-14%), oceans (9 tiles). Raising any of them gives you +1 TR (terraform rating). \
The game ends after the generation in which all three are maxed.
- TR counts as VP and as MC income every generation, so early TR is worth more.
- Standard projects are always available: sell patents (1 MC per card discarded), \
power plant 11 MC (+1 energy production), asteroid 14 MC (+1 temperature), aquifer \
18 MC (place ocean), greenery 23 MC (place greenery, +1 oxygen), city 25 MC (place city, \
+1 MC production).
- 8 plants convert to a greenery tile (+1 oxygen while not maxed, +1 VP); 8 heat \
converts to +1 temperature step.
- Tiles: greenery is 1 VP; each city scores 1 VP per adjacent greenery (anyone's). \
Placing next to an ocean gives 2 MC per adjacent ocean. Space bonuses give resources \
or cards. Cities cannot be placed next to other cities.
- Milestones (claim for 8 MC, 5 VP; at most 3 claimed per game, first come first \
served): Terraformer (35 TR), Mayor (3 cities), Gardener (3 greeneries), Builder \
(8 building tags), Planner (16 cards in hand).
- Awards (fund for 8/14/20 MC; at most 3 funded): Landlord (tiles), Banker (MC \
production), Scientist (science tags), Thermalist (heat resources), Miner (steel + \
titanium resources). At game end the leader of each funded award gets 5 VP; in a \
2-player game second place gets nothing, and a tie for first gives both players 5 VP.
- Steel pays 2 MC per unit for building-tag cards; titanium pays 3 MC per unit for \
space-tag cards. Card requirements (oxygen, temperature, oceans, tags) must be met \
to play a card.

General strategy:
- Early game (generations 1-4): build your economy. MC production, card draw and \
cheap production cards pay back many times over. Don't hoard cards you cannot afford \
to play soon; each card costs 3 MC to buy.
- Mid game: convert economy into TR and tiles; race for milestones you are close to; \
fund an award when you are clearly ahead and the opponent cannot easily catch up.
- Late game (when few global steps remain): prefer immediate VP and TR over \
production that will not pay back before the game ends.
- Watch the opponent: deny milestones they are about to claim; avoid raising a \
parameter that unlocks their key cards when it does not help you.
- Passing is fine when nothing you can do is worth its cost this generation.

How to answer: you will get the game state, one decision, and a numbered list of \
legal choices. Reply only in the requested JSON format, using the choice numbers. \
`reason` is one short sentence explaining the choice.
"""


_EARLY_DEFAULT = """- Early game (generations 1-4): build your economy. MC production, card draw and \
cheap production cards pay back many times over. Don't hoard cards you cannot afford \
to play soon; each card costs 3 MC to buy.
"""
_EARLY_ECONOMY = """- Early game (generations 1-4): cards are your main engine. Buy every card you can \
realistically play within about three generations, as long as you keep enough MC to \
play the best of them; a hand of 6-10 cards is normal early. MC production, card draw \
and cheap production cards pay back many times over.
- Standard projects are the least efficient way to spend MC (asteroid: 14 MC per TR; \
a power plant rarely pays back). Use them when no card in hand is playable and worth \
its cost, or late in the game to finish the global parameters or turn spare MC into VP.
- Cities: a city next to your greeneries scores 1 VP per adjacent greenery at game \
end and gives +1 MC production; plan city spots next to space for greeneries.
"""

# Strategy variants for tournaments (--prompt). Only "General strategy" differs.
SYSTEM_PROMPTS = {
    "default": DEFAULT_PROMPT,
    "economy": DEFAULT_PROMPT.replace(_EARLY_DEFAULT, _EARLY_ECONOMY),
}
assert SYSTEM_PROMPTS["economy"] != DEFAULT_PROMPT
SYSTEM_PROMPT = DEFAULT_PROMPT  # back-compat name


class CostCapReached(Exception):
    """Estimated spend for this seat reached --max-cost."""


def call_cost(model, usage):
    inp, out, cread = PRICES[model]
    cwrite = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cached = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (usage.input_tokens * inp + cwrite * inp * 1.25 + cached * cread
            + usage.output_tokens * out) / 1e6


def answer_schema(n, multi):
    choice = {"type": "integer", "enum": list(range(n))}
    key, value = ("choices", {"type": "array", "items": choice}) if multi else ("choice", choice)
    return {"type": "object", "properties": {key: value, "reason": {"type": "string"}},
            "required": [key, "reason"], "additionalProperties": False}


def question_text(q):
    if q.kind == "rank":  # order-significant multi-select (bot/search.py)
        ask = (f"Rank the best {q.min} to {q.max} of these, best first: list the choice "
               f"you would take first, then the next best. Order matters.")
        fmt = '{"choices": [<best>, <second>, ...], "reason": "..."}'
    elif q.min == q.max == 1:
        ask = "Choose exactly one."
        fmt = '{"choice": <number>, "reason": "..."}'
    else:
        ask = f"Choose between {q.min} and {q.max} of these (an empty list is allowed)." \
            if q.min == 0 else f"Choose between {q.min} and {q.max} of these."
        fmt = '{"choices": [<numbers>], "reason": "..."}'
    lines = [f"Decision: {q.title}", ask, "Choices:"]
    for i, label in enumerate(q.labels):
        detail = q.detail[i] if q.detail and i < len(q.detail) else ""
        lines.append(f"  {i}: {label}" + (f" — {detail}" if detail else ""))
    lines.append(f"Answer as JSON: {fmt}")
    return "\n".join(lines)


def check_indices(q, indices):
    """Return a problem description, or '' if the selection is valid."""
    if len(set(indices)) != len(indices):
        return "the same choice was listed more than once"
    if any(not 0 <= i < len(q.labels) for i in indices):
        return "a choice number is out of range"
    if not q.min <= len(indices) <= q.max:
        return f"you must choose between {q.min} and {q.max} items, not {len(indices)}"
    return ""


INPUT_RESPONSE_TS = (Path(__file__).resolve().parent.parent
                     / "upstream/src/common/inputs/InputResponse.ts")
RAW_NODE_LIMIT = 12000  # characters of prompt JSON shown to the fallback
RAW_SCHEMA = {"type": "object",
              "properties": {"response": {"type": "string"}, "reason": {"type": "string"}},
              "required": ["response", "reason"], "additionalProperties": False}


def response_shape(kind):
    """The TypeScript interface for `kind`'s response, from the upstream checkout."""
    try:
        source = INPUT_RESPONSE_TS.read_text()
    except OSError:
        return "(response type definitions unavailable)"
    for block in re.findall(r"export interface \w+ \{.*?\n\}", source, re.S):
        if re.search(rf"type:\s*'{re.escape(str(kind))}'", block):
            return block
    return f"(no response interface found for type '{kind}')"


class LLMChooser:
    def __init__(self, strong, cheap, max_cost, prior_spend=0.0, client=None,
                 prompt="default", aids=frozenset()):
        if prompt not in SYSTEM_PROMPTS:
            raise ValueError(f"unknown prompt {prompt!r}; known: {', '.join(SYSTEM_PROMPTS)}")
        self.system = SYSTEM_PROMPTS[prompt]
        unknown = [m for m in (strong, cheap) if m not in PRICES]
        if unknown:
            raise ValueError(f"no price data for {', '.join(unknown)}; "
                             f"known models: {', '.join(PRICES)}")
        self.models = {"strong": strong, "cheap": cheap}
        self.max_cost = max_cost
        self.spent = prior_spend
        # A call cut off by sleep or a network change hangs until the read timeout;
        # fail fast and let the SDK retry instead of waiting 10 min.
        self.client = client or anthropic.Anthropic(
            timeout=120.0, max_retries=3,
            # The installed Brotli is too old for the SDK's decoder ("process() takes no
            # keyword arguments"), so ask for gzip only.
            default_headers={"Accept-Encoding": "gzip"})
        self.summary = ""
        self.aids = frozenset(aids)

    def observe(self, player):
        """Called once per pending prompt; the summary is shared by its questions."""
        self.summary = game_summary(player, self.aids)

    def _call(self, tier, content, schema):
        if self.spent >= self.max_cost:
            raise CostCapReached(f"estimated spend ${self.spent:.2f} reached cap "
                                 f"${self.max_cost:.2f}")
        model = self.models[tier]
        kwargs = dict(
            model=model, max_tokens=MAX_TOKENS[tier],
            system=[{"type": "text", "text": self.system,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": content}],
            output_config={"effort": EFFORT[tier],
                           "format": {"type": "json_schema", "schema": schema}},
        )
        try:
            if model in FALLBACK_MODELS:
                resp = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.APIError as e:
            raise ChooserError(f"API error from {model}: {e}") from e
        served = getattr(resp, "model", None)  # a refusal fallback may serve the call
        cost = call_cost(served if served in PRICES else model, resp.usage)
        self.spent += cost
        return resp, model, cost

    def choose(self, q: Question) -> Decision:
        multi = q.kind == "rank" or not (q.min == q.max == 1)  # rank: list, best first
        schema = answer_schema(len(q.labels), multi)
        base = "\n\n".join(p for p in (self.summary, q.context, question_text(q)) if p)
        note, total = "", Decision([], cost=0.0)
        for attempt in range(2):
            resp, model, cost = self._call(q.tier, base + note, schema)
            total.cost += cost
            total.input_tokens += resp.usage.input_tokens
            total.output_tokens += resp.usage.output_tokens
            total.cache_read_tokens += getattr(resp.usage, "cache_read_input_tokens", 0) or 0
            total.model = getattr(resp, "model", model) or model
            if resp.stop_reason in ("refusal", "max_tokens"):
                note = f"\n\n(Previous answer ended with {resp.stop_reason}; answer briefly.)"
                continue
            try:
                text = next(b.text for b in resp.content if b.type == "text")
                data = json.loads(text)
                indices = data["choices"] if multi else [data["choice"]]
            except (StopIteration, json.JSONDecodeError, KeyError, TypeError) as e:
                note = f"\n\n(Previous answer was not valid JSON: {e}.)"
                continue
            problem = check_indices(q, indices)
            if problem:
                note = f"\n\n(Previous answer was invalid: {problem}. Try again.)"
                continue
            total.indices, total.reason = list(indices), str(data.get("reason", ""))
            return total
        raise ChooserError(f"{q.title}: no usable answer from the model "
                           f"({note.strip() or 'unknown problem'})")

    def raw_response(self, node, player, note=""):
        """Ask the strong model for the InputResponse JSON directly."""
        summary = self.summary or game_summary(player, self.aids)
        node_json = json.dumps(node, indent=1)
        if len(node_json) > RAW_NODE_LIMIT:
            node_json = (node_json[:RAW_NODE_LIMIT]
                         + f"\n... (truncated: {len(node_json) - RAW_NODE_LIMIT} more characters)")
        content = "\n\n".join(p for p in (
            summary, note,
            "The server is waiting for this input (JSON):\n" + node_json,
            "Its response must match this TypeScript type:\n" + response_shape(node.get("type")),
            'Answer as JSON: {"response": "<the response object, as a JSON string>", '
            '"reason": "..."}',
        ) if p)
        total, last = Decision([0], cost=0.0), ""
        for _ in range(2):
            resp, model, cost = self._call("strong", content + last, RAW_SCHEMA)
            total.cost += cost
            total.input_tokens += resp.usage.input_tokens
            total.output_tokens += resp.usage.output_tokens
            total.cache_read_tokens += getattr(resp.usage, "cache_read_input_tokens", 0) or 0
            total.model = getattr(resp, "model", model) or model
            if resp.stop_reason in ("refusal", "max_tokens"):
                last = f"\n\n(Previous answer ended with {resp.stop_reason}; answer briefly.)"
                continue
            try:
                data = json.loads(next(b.text for b in resp.content if b.type == "text"))
                response = json.loads(data["response"])
                if not isinstance(response, dict) or response.get("type") != node.get("type"):
                    raise ValueError(f"response type must be '{node.get('type')}'")
            except (StopIteration, KeyError, TypeError, ValueError) as e:
                last = f"\n\n(Previous answer was unusable: {e}.)"
                continue
            total.reason = str(data.get("reason", ""))
            return response, total
        raise ChooserError(f"fallback for '{node.get('type')}' failed ({last.strip()})")
