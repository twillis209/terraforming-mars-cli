"""Corporation starting budgets, read from the upstream card sources.

SelectInitialCards rejects a startup buy when cards x card cost exceeds the
corporation's starting MC (Luna Trade Federation +20; Beginner Corporation
exempt). cards.json has no corporations, so parse upstream/src/server/cards.
Without the upstream checkout this returns None and nothing is capped.
"""
import re
from functools import lru_cache
from pathlib import Path

UPSTREAM = Path(__file__).resolve().parent.parent / "upstream/src"


@lru_cache(maxsize=1)
def _table():
    try:
        names = dict(re.findall(r"^\s*(\w+)\s*=\s*'([^']+)'",
                                (UPSTREAM / "common/cards/CardName.ts").read_text(), re.M))
    except OSError:
        return {}
    table = {}
    for path in (UPSTREAM / "server/cards").rglob("*.ts"):
        text = path.read_text(errors="replace")
        mc = re.search(r"startingMegaCredits:\s*(\d+)", text)
        name = re.search(r"name:\s*CardName\.(\w+)", text)
        if not (mc and name and name.group(1) in names):
            continue
        cost = re.search(r"cardCost:\s*(\d+)", text)
        table[names[name.group(1)]] = (int(mc.group(1)), int(cost.group(1)) if cost else None)
    return table


def max_affordable(corporation, player_card_cost=3):
    """Most project cards the corporation can buy at startup, or None if unlimited/unknown."""
    if corporation == "Beginner Corporation":
        return None
    entry = _table().get(corporation)
    if entry is None:
        return None
    budget, card_cost = entry
    if corporation == "Luna Trade Federation":
        budget += 20
    cost = card_cost if card_cost is not None else player_card_cost
    return budget // cost if cost > 0 else None
