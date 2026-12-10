"""Turn the server's prompt tree into single questions and build the response.

Shapes: upstream/src/common/models/PlayerInputModel.ts (prompts) and
upstream/src/common/inputs/InputResponse.ts (responses).
"""
import json

import tfm
from bot.aids import requirement_facts
from bot.choosers import ChooserError, Decision, Infeasible, Question
from bot.corps import max_affordable
from bot.payment import PaymentError, choose_payment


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
    if node.get("type") == "or" and label.startswith("Claim a milestone"):
        # The server offers only claimable milestones; name them so the choice is informed.
        names = [tfm.title_of(o) for o in node.get("options") or []]
        if names:
            label += ": " + ", ".join(names)
    # Only selectable cards: listing greyed-out ones makes the model pick this
    # branch for a card it then can't play.
    cards = [c for c in node.get("cards") or [] if not c.get("isDisabled")]
    if cards:
        names = ", ".join(c["name"] for c in cards[:8])
        label += f": {names}" + (", ..." if len(cards) > 8 else "")
    return label


CARD_RESOURCE_KEYS = ("microbes", "floaters", "seeds", "graphene", "kuiperAsteroids",
                      "auroraiData", "spireScience", "lunaArchivesScience")
UNIT_KEYS = ("megacredits", "steel", "titanium", "plants", "energy", "heat")
# Cheapest production to give up first (rough value order).
LOSS_ORDER = ("heat", "energy", "plants", "megacredits", "steel", "titanium")


def _extra(node):
    return {k: node.get(k, 0) or 0 for k in CARD_RESOURCE_KEYS}


def _card_tags(card):
    recs = tfm.card_info(card["name"])
    return {str(t).lower() for t in (recs[0].get("tags") or [])} if recs else set()


def _card_can_use(node, card):
    """Mirror Player.paymentOptionsForCard: the prompt's paymentOptions only
    carries player-level flags (heat, plants, LTF titanium); tag-based ones
    (steel, titanium, ...) come from the card, so derive them from bundled tags."""
    can_use = dict(node.get("paymentOptions") or {})
    if isinstance(card.get("standardProjectCanPayWith"), dict):  # standard project
        return {"heat": can_use.get("heat", False), **card["standardProjectCanPayWith"]}
    tags = _card_tags(card)
    can_use.update({
        "steel": "building" in tags or can_use.get("steel", False),
        "titanium": "space" in tags or can_use.get("titanium", False),
        "seeds": "plant" in tags, "microbes": "plant" in tags,
        "floaters": "venus" in tags, "graphene": bool(tags & {"city", "space"}),
        "lunaArchivesScience": "moon" in tags,
    })
    return can_use


def _is_undo(node):
    return tfm.title_of(node).strip().lower().startswith("undo")


def _viable(node):
    """False for a branch the server lists but that can't be taken (all cards greyed
    out), or that the bot must never take (undo: it would loop on paid calls)."""
    if _is_undo(node):
        return False
    if node.get("type") in ("projectCard", "card") and node.get("cards"):
        live = [c for c in node["cards"] if not c.get("isDisabled")]
        return len(live) >= max(1, node.get("min", 1) if node["type"] == "card" else 1)
    return True


def _payment_for(amount, player, node, card=None):
    can_use = (_card_can_use(node, card) if card is not None
               else dict(node.get("paymentOptions") or {}))
    reserve = (card or {}).get("reserveUnits") or node.get("reserveUnits")
    return choose_payment(amount, player, can_use, _extra(node), reserve)


def _player_label(player, color):
    for pl in player.get("players", []):
        if pl.get("color") == color:
            return f"{pl.get('name')} ({color})"
    return str(color)


class Resolver:
    """One resolve pass over a prompt tree; collects the decisions made."""

    def __init__(self, player, chooser, aids=frozenset()):
        self.player = player
        self.chooser = chooser
        self.aids = frozenset(aids)
        self.decisions: list[tuple[Question, Decision, tuple]] = []
        self.context = ""  # appended to every question (e.g. rejection notes)

    # -- asking -----------------------------------------------------------
    def ask(self, q: Question, path) -> list[int]:
        if self.context:
            q.context = (q.context + "\n" + self.context).strip()
        n = len(q.labels)
        if q.min > n:
            raise Infeasible(f"{q.title}: needs {q.min} of only {n} choices")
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
            raw = getattr(self.chooser, "raw_response", None)
            if raw is None:
                raise Unhandled(node)
            # Generic fallback: the model writes the response JSON directly.
            response, d = raw(node, self.player, self.context)
            title = tfm.title_of(node) or str(kind)
            q = Question(f"fallback:{kind}", title, [json.dumps(response)], 1, 1, "strong")
            print(f"bot: FALLBACK used for unhandled prompt type {kind!r}", flush=True)
            self.decisions.append((q, d, path + (title,)))
            return response
        return handler(node, path + (tfm.title_of(node) or str(kind),))

    def h_option(self, node, path):
        return {"type": "option"}

    def h_and(self, node, path):
        return {"type": "and",
                "responses": [self.resolve(opt, path) for opt in node["options"]]}

    def h_or(self, node, path):
        options = node["options"]
        # Undo is hidden from every chooser, even when nothing else is viable.
        undo = {i for i, o in enumerate(options) if _is_undo(o)}
        offered = ([i for i, o in enumerate(options) if _viable(o)]
                   or [i for i in range(len(options)) if i not in undo])
        for attempt in range(2):
            q = Question("or", tfm.title_of(node),
                         [option_label(options[i]) for i in offered], 1, 1,
                         tier_for(node, self.player, path[:-1]))
            i = offered[self.ask(q, path)[0]]
            try:
                return {"type": "or", "index": i, "response": self.resolve(options[i], path)}
            except Infeasible as e:
                # e.g. nothing affordable down this branch: drop it and re-ask once.
                # Other ChooserErrors (API failure, unusable output) propagate.
                if attempt or len(offered) < 2:
                    raise
                offered.remove(i)
                self.context = (self.context + f"\nNote: '{option_label(options[i])}'"
                                f" is not possible right now ({e}).").strip()

    def h_card(self, node, path, kind="card", tier=None, context="", max_cap=None):
        cards = [c for c in node.get("cards", []) if not c.get("isDisabled")]
        most = min(node.get("max", 1), len(cards))
        if max_cap is not None:
            most = max(node.get("min", 1), min(most, max_cap))
        tier = tier or tier_for(node, self.player, path[:-1])
        details = [card_detail(c) for c in cards]
        if "playable" in self.aids and tier == "strong":  # card offers: buys, drafts
            for i, c in enumerate(cards):
                facts = requirement_facts(c["name"], self.player)
                if facts:
                    details[i] += " [now: " + "; ".join(facts) + "]"
        q = Question(kind, tfm.title_of(node), [card_label(c) for c in cards],
                     node.get("min", 1), most, tier, context, details)
        chosen = self.ask(q, path)
        return {"type": "card", "cards": [cards[i]["name"] for i in chosen]}

    def h_initialCards(self, node, path):
        groups = node["options"]
        offer = "\n".join(
            f"- {tfm.title_of(g)} (choose {g.get('min')}-{g.get('max')}): "
            + ", ".join(c["name"] for c in g.get("cards", [])) for g in groups)
        responses, decided, corporation = [], [], None
        for g in groups:
            title = tfm.title_of(g)
            part = title.lower().replace("select ", "").replace(" ", "_")
            context = "Startup choices on offer:\n" + offer
            if decided:
                context += "\nDecided so far: " + "; ".join(decided)
            cap = None
            if corporation and "buy" in title.lower():
                # The server rejects buys costing more than the corporation's starting MC.
                cap = max_affordable(corporation, self.player.get("cardCost", 3))
                if cap is not None:
                    context += f"\n{corporation} can afford at most {cap} cards."
            r = self.h_card(g, path + (title,), "initialCards:" + part, "strong", context, cap)
            if "corporation" in title.lower() and r["cards"]:
                corporation = r["cards"][0]
            decided.append(f"{title}: {', '.join(r['cards']) or 'none'}")
            responses.append(r)
        return {"type": "initialCards", "responses": responses}

    def pick_one(self, node, path, values, labels=None, kind=None):
        q = Question(kind or node["type"], tfm.title_of(node),
                     labels or [str(v) for v in values], 1, 1,
                     tier_for(node, self.player, path[:-1]))
        return values[self.ask(q, path)[0]]

    def h_projectCard(self, node, path):
        cards = [c for c in node.get("cards", []) if not c.get("isDisabled")]
        affordable = []
        for c in cards:
            try:
                affordable.append((c, _payment_for(c.get("calculatedCost", 0), self.player, node, c)))
            except PaymentError:
                continue
        if not affordable:
            raise Infeasible(f"{tfm.title_of(node)}: no card is affordable")
        q = Question("projectCard", tfm.title_of(node),
                     [card_label(c) for c, _ in affordable], 1, 1,
                     tier_for(node, self.player, path[:-1]), "",
                     [card_detail(c) for c, _ in affordable])
        card, payment = affordable[self.ask(q, path)[0]]
        return {"type": "projectCard", "card": card["name"], "payment": payment}

    def h_payment(self, node, path):
        try:
            payment = _payment_for(node.get("amount", 0), self.player, node)
        except PaymentError as e:
            raise Infeasible(f"{tfm.title_of(node)}: {e}") from e
        self.decisions.append((Question("payment", tfm.title_of(node),
                                        [json.dumps({k: v for k, v in payment.items() if v})],
                                        1, 1, "cheap"),
                               Decision([0], reason="fixed payment rule"), path))
        return {"type": "payment", "payment": payment}

    def h_space(self, node, path):
        ids = list(node.get("spaces", []))
        labels = []
        for sid in ids:
            try:
                labels.append(tfm.space_lines(self.player, [sid])[0].strip())
            except (KeyError, IndexError, TypeError):
                labels.append(str(sid))
        return {"type": "space", "spaceId": self.pick_one(node, path, ids, labels)}

    def h_amount(self, node, path):
        lo, hi = int(node.get("min", 0)), int(node.get("max", 0))
        values = list(range(lo, hi + 1))
        if len(values) > 50:
            step = (hi - lo) / 19
            values = sorted({lo, hi, *(round(lo + step * i) for i in range(1, 19))})
        return {"type": "amount", "amount": self.pick_one(node, path, values)}

    def h_player(self, node, path):
        colors = list(node.get("players", []))
        labels = [_player_label(self.player, c) for c in colors]
        return {"type": "player", "player": self.pick_one(node, path, colors, labels)}

    def h_delegate(self, node, path):
        colors = list(node.get("players", []))
        labels = [_player_label(self.player, c) for c in colors]
        return {"type": "delegate", "player": self.pick_one(node, path, colors, labels)}

    def h_colony(self, node, path):
        names = [c["name"] for c in node.get("coloniesModel", [])]
        return {"type": "colony", "colonyName": self.pick_one(node, path, names)}

    def h_party(self, node, path):
        return {"type": "party", "partyName": self.pick_one(node, path, list(node.get("parties", [])))}

    def h_globalEvent(self, node, path):
        names = list(node.get("globalEventNames", []))
        return {"type": "globalEvent", "globalEventName": self.pick_one(node, path, names)}

    def h_resource(self, node, path):
        return {"type": "resource", "resource": self.pick_one(node, path, list(node.get("include", [])))}

    def h_resources(self, node, path):
        """Gain `count` standard resources: the model picks one type for all of them."""
        count = int(node.get("count", 0))
        key = self.pick_one(node, path, list(UNIT_KEYS),
                        [f"{count} {k}" for k in UNIT_KEYS])
        units = {k: 0 for k in UNIT_KEYS}
        units[key] = count
        return {"type": "resources", "units": units}

    def h_productionToLose(self, node, path):
        pay = node.get("payProduction") or {}
        left, have = int(pay.get("cost", 0)), dict(pay.get("units") or {})
        units = {k: 0 for k in UNIT_KEYS}
        for key in LOSS_ORDER:
            take = min(left, max(0, int(have.get(key, 0) or 0)))
            units[key] = take
            left -= take
        if left > 0:
            raise Infeasible(f"{tfm.title_of(node)}: cannot lose {pay.get('cost')} production")
        self.decisions.append((Question("productionToLose", tfm.title_of(node),
                                        [json.dumps({k: v for k, v in units.items() if v})],
                                        1, 1, "cheap"),
                               Decision([0], reason="cheapest production first"), path))
        return {"type": "productionToLose", "units": units}


def resolve(node, player, chooser, context="", aids=frozenset()):
    """Return (InputResponse dict, decisions) for the pending prompt `node`."""
    r = Resolver(player, chooser, aids)
    r.context = context
    return r.resolve(node), r.decisions
