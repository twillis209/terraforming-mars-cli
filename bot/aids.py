"""Decision-time facts for the model, each behind a `tfmbot.py --aids` name.

Anti-goal: wrong facts. Requirement bonuses (Adaptation Technology, Inventrix,
Special Design, ...) shift global requirements, so a computed requirement is
stated as a fact ("requires X (now Y)"), never as "not playable". Only the
server's Play project card list says what is playable, and only in the
top-level action menu.
"""
import json
from functools import lru_cache
from pathlib import Path

import tfm

AIDS = ("playable", "awards", "cities")
GENFILES = Path(__file__).resolve().parent.parent / "upstream/src/genfiles/cards.json"
PRODUCTION_KEY = {"megacredits": "megaCreditProduction", "steel": "steelProduction",
                  "titanium": "titaniumProduction", "plants": "plantProduction",
                  "energy": "energyProduction", "heat": "heatProduction"}
GLOBALS = {  # requirement key -> (view key, requirement text, current-value unit)
    "temperature": ("temperature", "{}°C", "°C"),
    "oxygen": ("oxygenLevel", "{}% oxygen", "%"),
    "oceans": ("oceans", "{} oceans", ""),
    "venus": ("venusScaleLevel", "{}% Venus", "%"),
}
CHECKED = set(GLOBALS) | {"tag", "greeneries", "cities", "production", "tr"}
FLAGS = {"count", "max", "all", "nextTo", "text"}
# Expansions that change tag, tile or city rules the checks below don't model
# (Earth Embassy, Habitat Marte, Wetlands, Ocean City, ...): without them only.
SAFE_EXPANSIONS = {"corpera", "prelude"}
BOARD_FACTS = {"tag", "greeneries", "cities"}


def _base_rules(player):
    exp = (player.get("gameOptions") or {}).get("expansions") or {}
    return not any(on for name, on in exp.items() if name not in SAFE_EXPANSIONS)


@lru_cache(maxsize=1)
def _table():
    try:
        return {c["name"]: c.get("requirements") or [] for c in json.loads(GENFILES.read_text())}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def requirements(name):
    """The card's structured requirements, or None when unknown."""
    return _table().get(name)


def _me(player):
    return next((pl for pl in player.get("players", [])
                 if pl.get("color") == player.get("color")), {})


def _tag_counts(pl):
    tags = pl.get("tags") or {}
    if isinstance(tags, list):
        return {t["tag"]: t.get("count", 0) for t in tags}
    return dict(tags)


def _fact(req, player):
    """One requirement -> a fact string if unmet by the raw value, "" if met, None if unchecked."""
    kind = next((k for k in req if k not in FLAGS), None)
    if kind not in CHECKED or req.get("nextTo"):
        return None
    if kind in BOARD_FACTS and not _base_rules(player):
        return None
    need, is_max = req.get("count", 1), bool(req.get("max"))
    others = [pl for pl in player.get("players", []) if pl.get("color") != player.get("color")]
    if kind in GLOBALS:
        key, fmt, unit = GLOBALS[kind]
        now = player.get(key)
        if now is None:
            return None
        if (now <= need) if is_max else (now >= need):
            return ""
        if kind == "temperature":
            want = f"{need}°C or colder" if is_max else f"{need}°C or warmer"
        else:
            want = ("at most " if is_max else "") + fmt.format(need)
        return f"requires {want} (now {now}{unit})"
    if kind == "tag":
        tag = req["tag"]
        mine = _tag_counts(_me(player) or player)
        have = mine.get(tag, 0) + (0 if is_max else mine.get("wild", 0))
        if req.get("all"):
            have += sum(_tag_counts(pl).get(tag, 0) for pl in others)
        who = "in play" if req.get("all") else "you have"
        word = f"{need} {tag} tag" + ("s" if need != 1 else "")
    elif kind == "greeneries":
        have = sum(1 for s in player.get("spaces", []) if s.get("tileType") == 0
                   and (req.get("all") or s.get("color") == player.get("color")))
        who = "in play" if req.get("all") else "you have"
        word = f"{need} greener" + ("ies" if need != 1 else "y")
    elif kind == "cities":
        have = (_me(player) or player).get("citiesCount") or 0
        if req.get("all"):
            have += sum(pl.get("citiesCount") or 0 for pl in others)
        who = "in play" if req.get("all") else "you have"
        word = f"{need} cit" + ("ies" if need != 1 else "y") + (" in play" if req.get("all") else "")
    elif kind == "production":
        res = req["production"]
        have = (_me(player) or player).get(PRODUCTION_KEY.get(res, ""), player.get(PRODUCTION_KEY.get(res, "")))
        if have is None:
            return None
        who, word = "you have", f"{need} {res} production"
    else:  # tr
        have = player.get("terraformRating")
        if have is None:
            return None
        who, word = "you have", f"TR {need}"
    if (have <= need) if is_max else (have >= need):
        return ""
    return f"requires {'at most ' if is_max else ''}{word} ({who} {have})"


def requirement_facts(name, player):
    """Unmet requirements of a card, as facts against the raw current values."""
    facts, unchecked = [], False
    for req in requirements(name) or []:
        f = _fact(req, player)
        if f is None:
            unchecked = True
        elif f:
            facts.append(f)
    if unchecked:
        facts.append("has other requirements (not checked)")
    return facts


def playable_names(waiting_for):
    """Names the server says are playable now, in the top-level action menu; else None.

    The server omits the Play project card option when nothing is playable, so
    an action menu without it means the empty set."""
    wf = waiting_for or {}
    if wf.get("type") != "or" or not tfm.title_of(wf).startswith("Take your"):
        return None
    for o in wf.get("options") or []:
        if o.get("type") == "projectCard" and tfm.title_of(o).startswith("Play project card"):
            return {c["name"] for c in o.get("cards") or [] if not c.get("isDisabled")}
    return set()


def hand_note(card, player, playable):
    """Short note for a hand card: server playability where known, else requirement facts."""
    if playable is not None and card["name"] in playable:
        return "playable now"
    facts = requirement_facts(card["name"], player)
    if playable is None:
        return "; ".join(facts)
    return "not playable now" + (": " + "; ".join(facts) if facts else " (reason not known)")


AWARD_COSTS = (8, 14, 20)
CITY_TILE_TYPES = (2, 3)  # city, capital


def award_lines(player):
    """Per award, this seat's standing against the opponent (2-player games only)."""
    players = player.get("players", [])
    if len(players) != 2:
        return []
    me = player.get("color")
    awards = player.get("awards") or []
    funded = sum(1 for a in awards if a.get("playerName"))
    lines = []
    for a in awards:
        scores = {s["color"]: s["score"] for s in a.get("scores") or []}
        if me not in scores or len(scores) != 2:
            continue
        mine = scores[me]
        theirs = next(v for c, v in scores.items() if c != me)
        verdict = ("winning (5 VP)" if mine > theirs else "losing (0 VP)" if mine < theirs
                   else "tied (5 VP each)")
        if a.get("playerName"):
            state = "funded"
        elif funded < len(AWARD_COSTS):
            state = f"unfunded, fund for {AWARD_COSTS[funded]} MC"
        else:
            continue
        lines.append(f"Award {a['name']} ({state}): you {mine}, opponent {theirs} — "
                     + ("you are " if verdict != "tied (5 VP each)" else "") + verdict)
    return lines


def best_city_spaces(player, n=3):
    """Legal city spaces (Tharsis only) as (id, adjacent greeneries of any owner,
    adjacent empty land spaces), best first."""
    if (player.get("gameOptions") or {}).get("boardName") != "tharsis" \
            or not _base_rules(player):
        return []
    board = [s for s in player.get("spaces", []) if s.get("y", -1) >= 0]
    by_coord = {(s["x"], s["y"]): s for s in board}
    me = player.get("color")

    def open_land(s):
        return (s.get("spaceType") == "land" and s.get("tileType") is None
                and s.get("id") != "31" and s.get("highlight") != "noctis")

    out = []
    for s in board:
        if not open_land(s) or s.get("color") not in (None, me):
            continue
        adj = tfm.neighbors(s, by_coord)
        if any(a.get("tileType") in CITY_TILE_TYPES for a in adj):
            continue
        out.append((s["id"], sum(1 for a in adj if a.get("tileType") == 0),
                    sum(1 for a in adj if open_land(a))))
    out.sort(key=lambda t: (t[1], t[2]), reverse=True)
    return out[:n]


def city_line(player):
    """One summary line naming the best open city spaces, or ""."""
    best = best_city_spaces(player)
    if not best:
        return ""
    return ("Best open city spaces (adjacent greeneries / empty land): "
            + ", ".join(f"{sid} ({g}/{e})" for sid, g, e in best))
