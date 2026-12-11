"""Rule-based player: a greedy terraformer with no look-ahead.

Free to run, finishes games, and plays far better than random, so it serves as
the playout policy for search and as a baseline opponent (`--chooser rule`).
"""
import random
import re

from bot.choosers import Decision, Question

# Standard projects worth buying, best first (City only from CITY_GEN).
SP_ORDER = ["Greenery", "Aquifer", "Asteroid:SP", "City"]
CITY_GEN = 8
# Top-level action menu, best first. Never Sell patents, never Undo.
TOP_ORDER = ["Claim a milestone", "Convert 8 plants", "Convert 7 plants", "Convert 8 heat",
             "Convert 7 heat", "Play project card", "Perform an action from a played card",
             "Take first action"]
TOP_TITLES = ("Take your", "Select one option")
INITIAL_BUY = 5
STOP_BUYING_GEN = 9  # from this generation on, buy no cards


def card_cost(label: str) -> int:
    m = re.search(r"\(cost (\d+)\)", label)
    return int(m.group(1)) if m else 0


class RuleChooser:
    """`epsilon`: chance, at the top-level action menu ("Take your ... action"), of
    a uniform pick among the options other than Undo and Sell patents instead of
    the rule. Playouts use it so late-game lines keep a real spread; 0 (the
    default, and `--chooser rule`) draws no extra random numbers."""

    def __init__(self, seed: int | None = None, epsilon: float = 0.0):
        self.rng = random.Random(seed)
        self.epsilon = epsilon
        self.gen: int = 1
        self.color: str | None = None

    def observe(self, player: dict) -> None:
        self.gen = player.get("generation", 1)
        self.color = player.get("color")

    @staticmethod
    def _pick(i: int) -> Decision:
        return Decision([i], model="rule")

    def _random(self, q: Question) -> Decision:
        hi = min(q.max, len(q.labels))
        n = self.rng.randint(min(q.min, hi), hi) if q.kind != "or" else 1
        n = max(n, min(q.min, hi))
        return Decision(sorted(self.rng.sample(range(len(q.labels)), n)), model="rule")

    def _top_menu(self, labels: list[str], find) -> Decision:
        for prefix in TOP_ORDER:
            i = find(prefix)
            if i is not None:
                return self._pick(i)
        i = find("Standard projects")
        wanted = SP_ORDER[:3] + (["City"] if self.gen >= CITY_GEN else [])
        if i is not None and any(s in labels[i] for s in wanted):
            return self._pick(i)
        i = find("Pass for this generation")
        if i is None:
            i = find("End Turn")
        if i is None:  # anything but Undo or Sell patents
            i = next((j for j, l in enumerate(labels)
                      if not l.startswith(("Undo", "Sell patents"))), 0)
        return self._pick(i)

    def _space_score(self, label: str, title: str) -> float:
        near = label.split("next to:")[1] if "next to:" in label else ""
        bonus = 0.0
        if "bonus=" in label:
            bonus = len(re.search(r"bonus=(\S*)", label).group(1).replace("-", "")) / 2
        s = bonus + (2 if "+2MC" in label else 0)
        t = title.lower()
        if "city" in t:
            s += 2 * near.count("greenery(")
        elif "greenery" in t or "plants into" in title:
            s += 2 * near.count(f"city({self.color})") + 0.5 * near.count("greenery(")
        return s + self.rng.random() * 0.1

    def choose(self, q: Question) -> Decision:
        labels, title = q.labels, q.title

        def find(prefix):
            return next((i for i, l in enumerate(labels) if l.startswith(prefix)), None)

        if q.kind == "or" and title.startswith(TOP_TITLES):
            if self.epsilon and title.startswith("Take your") \
                    and self.rng.random() < self.epsilon:
                legal = [i for i, l in enumerate(labels)
                         if not l.startswith(("Undo", "Sell patents"))]
                if legal:
                    return self._pick(self.rng.choice(legal))
            return self._top_menu(labels, find)
        if q.kind == "projectCard" and title.startswith("Standard projects"):
            for s in SP_ORDER:
                i = find(s)
                if i is not None:
                    return self._pick(i)
        if q.kind == "projectCard":
            return self._pick(max(range(len(labels)), key=lambda i: card_cost(labels[i])))
        if "to buy" in title:
            if "initial" in title:
                want = INITIAL_BUY
            else:
                want = 0 if self.gen >= STOP_BUYING_GEN else self.rng.choice([1, 2])
            n = max(q.min, min(want, q.max, len(labels)))
            return Decision(sorted(self.rng.sample(range(len(labels)), n)), model="rule")
        if q.kind == "space":
            return self._pick(max(range(len(labels)),
                                  key=lambda i: self._space_score(labels[i], title)))
        if q.kind == "or" and "remove" in title:
            theirs = [(int(re.search(r"(\d+)", l).group(1)), i) for i, l in enumerate(labels)
                      if l.startswith("Remove") and not l.endswith(f"from {self.color}")]
            if theirs:
                return self._pick(max(theirs)[1])
            skip = find("Skip")
            return self._pick(skip if skip is not None else 0)
        if q.kind == "or" and title.startswith("Place any final greenery"):
            return self._pick(0)
        if q.kind == "amount":
            return self._pick(len(labels) - 1)
        return self._random(q)
