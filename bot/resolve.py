"""Turn the server's prompt tree into single questions and build the response.

Shapes: upstream/src/common/models/PlayerInputModel.ts (prompts) and
upstream/src/common/inputs/InputResponse.ts (responses).
"""
import tfm
from bot.choosers import ChooserError, Decision, Question


class Unhandled(Exception):
    """A prompt type the resolver has no handler for."""

    def __init__(self, node):
        super().__init__(f"unhandled prompt type: {node.get('type')}")
        self.node = node


def tier_for(node, player, path):
    """Strong model for strategic decisions, cheap for the rest."""
    kind = node.get("type")
    phase = str(player.get("phase", ""))
    if kind in ("initialCards", "projectCard"):
        return "strong"
    if kind == "card" and (tfm.is_research_purchase(node) or "draft" in phase):
        return "strong"
    if kind == "or" and not path and phase == "action":
        return "strong"
    return "cheap"


def card_label(card):
    label = card["name"]
    if card.get("calculatedCost") is not None:
        label += f" (cost {card['calculatedCost']})"
    if card.get("resources"):
        label += f" [{card['resources']} resources]"
    return label


def card_detail(card):
    try:
        return tfm.card_rules(card)
    except Exception:  # bundled rules are a convenience, never fatal
        return "(rules unavailable)"


def option_label(node):
    label = tfm.title_of(node) or node.get("buttonLabel") or node.get("type", "?")
    cards = node.get("cards") or []
    if cards:
        names = ", ".join(c["name"] for c in cards[:8])
        label += f": {names}" + (", ..." if len(cards) > 8 else "")
    return label


class Resolver:
    """One resolve pass over a prompt tree; collects the decisions made."""

    def __init__(self, player, chooser):
        self.player = player
        self.chooser = chooser
        self.decisions: list[tuple[Question, Decision, tuple]] = []
        self.context = ""  # appended to every question (e.g. rejection notes)

    # -- asking -----------------------------------------------------------
    def ask(self, q: Question, path) -> list[int]:
        if self.context:
            q.context = (q.context + "\n" + self.context).strip()
        n = len(q.labels)
        if q.min > n:
            raise ChooserError(f"{q.title}: needs {q.min} of only {n} choices")
        if n == 1 and q.min == 1:
            d = Decision([0], reason="only choice")
        elif q.min == q.max == n:
            d = Decision(list(range(n)), reason="all required")
        elif q.max == 0:
            d = Decision([], reason="nothing selectable")
        else:
            d = self.chooser.choose(q)
            idx = d.indices
            if (len(set(idx)) != len(idx) or any(not 0 <= i < n for i in idx)
                    or not q.min <= len(idx) <= q.max):
                raise ChooserError(f"{q.title}: invalid selection {idx}")
        self.decisions.append((q, d, path))
        return d.indices

    # -- dispatch ---------------------------------------------------------
    def resolve(self, node, path=()):
        kind = node.get("type")
        handler = getattr(self, "h_" + str(kind), None)
        if handler is None:
            raise Unhandled(node)
        return handler(node, path + (tfm.title_of(node) or str(kind),))

    def h_option(self, node, path):
        return {"type": "option"}

    def h_and(self, node, path):
        return {"type": "and",
                "responses": [self.resolve(opt, path) for opt in node["options"]]}

    def h_or(self, node, path):
        options = node["options"]
        q = Question("or", tfm.title_of(node), [option_label(o) for o in options],
                     1, 1, tier_for(node, self.player, path[:-1]))
        i = self.ask(q, path)[0]
        return {"type": "or", "index": i, "response": self.resolve(options[i], path)}

    def h_card(self, node, path, kind="card", tier=None, context=""):
        cards = [c for c in node.get("cards", []) if not c.get("isDisabled")]
        q = Question(kind, tfm.title_of(node), [card_label(c) for c in cards],
                     node.get("min", 1), min(node.get("max", 1), len(cards)),
                     tier or tier_for(node, self.player, path[:-1]), context,
                     [card_detail(c) for c in cards])
        chosen = self.ask(q, path)
        return {"type": "card", "cards": [cards[i]["name"] for i in chosen]}

    def h_initialCards(self, node, path):
        groups = node["options"]
        offer = "\n".join(
            f"- {tfm.title_of(g)} (choose {g.get('min')}-{g.get('max')}): "
            + ", ".join(c["name"] for c in g.get("cards", [])) for g in groups)
        responses, decided = [], []
        for g in groups:
            title = tfm.title_of(g)
            part = title.lower().replace("select ", "").replace(" ", "_")
            context = "Startup choices on offer:\n" + offer
            if decided:
                context += "\nDecided so far: " + "; ".join(decided)
            r = self.h_card(g, path + (title,), "initialCards:" + part, "strong", context)
            decided.append(f"{title}: {', '.join(r['cards']) or 'none'}")
            responses.append(r)
        return {"type": "initialCards", "responses": responses}


def resolve(node, player, chooser, context=""):
    """Return (InputResponse dict, decisions) for the pending prompt `node`."""
    r = Resolver(player, chooser)
    r.context = context
    return r.resolve(node), r.decisions
