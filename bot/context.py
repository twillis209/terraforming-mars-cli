"""Compact game-state text for the model, built from tfm.py's renderers."""
import contextlib
import io

import tfm
from bot import aids as aidmod


def _status_text(player):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        tfm.cmd_status(player)
    return buf.getvalue().strip()


def _hand(player, aids=frozenset()):
    cards = player.get("cardsInHand") or []
    if not cards:
        return "Hand: (empty)"
    lines = [f"Hand ({len(cards)}):"]
    playable = aidmod.playable_names(player.get("waitingFor")) if "playable" in aids else None
    for c in cards:
        cost = c.get("calculatedCost")
        note = aidmod.hand_note(c, player, playable) if "playable" in aids else ""
        lines.append(f"  - {c['name']}" + (f" (cost {cost})" if cost is not None else "")
                     + (f" [{note}]" if note else "") + f": {tfm.card_rules(c)}")
    return "\n".join(lines)


def _opponents(player):
    lines = []
    for pl in player.get("players", []):
        if pl.get("color") == player.get("color"):
            continue
        tags = pl.get("tags") or {}
        tag_text = ", ".join(f"{k} {v}" for k, v in sorted(tags.items()) if v) \
            if isinstance(tags, dict) else ""
        played = ", ".join(c["name"] for c in pl.get("tableau", []))
        lines.append(
            f"Opponent {pl.get('name')} ({pl.get('color')}): TR {pl.get('terraformRating')}, "
            f"MC {pl.get('megacredits')}/+{pl.get('megacreditProduction')}, "
            f"steel {pl.get('steel')}/+{pl.get('steelProduction')}, "
            f"ti {pl.get('titanium')}/+{pl.get('titaniumProduction')}, "
            f"plants {pl.get('plants')}/+{pl.get('plantProduction')}, "
            f"energy {pl.get('energy')}/+{pl.get('energyProduction')}, "
            f"heat {pl.get('heat')}/+{pl.get('heatProduction')}, "
            f"hand {pl.get('cardsInHandNbr')} cards\n  tags: {tag_text or '-'}\n"
            f"  played: {played or '-'}")
    return "\n".join(lines)


def _milestones_awards(player):
    lines = []
    for m in player.get("milestones") or []:
        owner = m.get("playerName")
        scores = ", ".join(f"{s['color']} {s['score']}" for s in m.get("scores", []))
        lines.append(f"Milestone {m['name']}: " + (f"claimed by {owner}" if owner else
                                                    f"open ({scores})"))
    for a in player.get("awards") or []:
        owner = a.get("playerName")
        scores = ", ".join(f"{s['color']} {s['score']}" for s in a.get("scores", []))
        lines.append(f"Award {a['name']}: " + (f"funded by {owner}" if owner else "unfunded")
                     + (f" ({scores})" if scores else ""))
    return "\n".join(lines)


def _recent_log(player, n=8):
    try:
        entries = tfm.fetch("/api/game/logs", id=tfm.current_player_id(),
                            generation=player.get("generation"))
    except Exception:  # context is best-effort; never block a decision on it
        return ""
    return "Recent log:\n" + "\n".join("  " + tfm.format_log_entry(e) for e in entries[-n:])


def game_summary(player, aids=frozenset()):
    """Everything this seat can see that matters for a decision, as text.

    `aids`: names from bot.aids.AIDS adding decision-time facts; empty = baseline."""
    standings = _milestones_awards(player)
    if "awards" in aids:
        standings = "\n".join(x for x in [standings, *aidmod.award_lines(player)] if x)
    parts = [_status_text(player), _hand(player, aids), _opponents(player), standings,
             aidmod.city_line(player) if "cities" in aids else "", _recent_log(player)]
    return "\n\n".join(p for p in parts if p)
