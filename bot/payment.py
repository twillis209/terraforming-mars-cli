"""Fixed payment rule for the bot (see the design doc's "Payment rule").

Steel/titanium first (no redundant units), then MC, then heat, plants and
card resources only if MC falls short. No model call.
"""
import math

import tfm

# DEFAULT_PAYMENT_VALUES in upstream/src/common/inputs/Payment.ts
CARD_RESOURCE_VALUES = {
    "microbes": 2, "floaters": 3, "seeds": 5, "auroraiData": 3, "graphene": 4,
    "spireScience": 2, "lunaArchivesScience": 1, "kuiperAsteroids": 1,
}


class PaymentError(Exception):
    """No legal payment covers the amount."""


def _avail(player, extra, reserve, key):
    stock = (extra or {}).get(key) if key in CARD_RESOURCE_VALUES else player.get(
        "megaCredits" if key == "megacredits" else key)
    return max(0, (stock or 0) - (reserve or {}).get(key, 0))


def choose_payment(amount, player, can_use, extra=None, reserve=None):
    """Return a full payment dict (all tfm.PAYMENT_KEYS) covering `amount`.

    can_use: the prompt's paymentOptions / standardProjectCanPayWith.
    extra: card-resource counts listed on the prompt (microbes, floaters, ...).
    reserve: units that must not be spent (prompt/card reserveUnits).
    """
    can_use = can_use or {}
    sv = player.get("steelValue", 2)
    tv = player.get("titaniumValue", 3)
    if not can_use.get("titanium") and can_use.get("lunaTradeFederationTitanium"):
        tv -= 1
    steel_max = _avail(player, extra, reserve, "steel") if can_use.get("steel") else 0
    ti_allowed = can_use.get("titanium") or can_use.get("lunaTradeFederationTitanium")
    ti_max = _avail(player, extra, reserve, "titanium") if ti_allowed else 0

    best = None
    for s in range(min(steel_max, amount // sv + 1) + 1):
        for t in range(min(ti_max, amount // max(tv, 1) + 1) + 1):
            covered = s * sv + t * tv
            overpay = max(0, covered - amount)
            if (s and overpay >= sv) or (t and overpay >= tv):
                continue  # a redundant unit
            key = (max(0, amount - covered), overpay, t)
            if best is None or key < best[0]:
                best = (key, s, t)
    _, s, t = best
    payment = {"steel": s, "titanium": t}
    remainder = max(0, amount - s * sv - t * tv)

    mc = min(remainder, _avail(player, extra, reserve, "megacredits"))
    payment["megacredits"] = mc
    short = remainder - mc
    extras = [("heat", 1), ("plants", 3)] + list(CARD_RESOURCE_VALUES.items())
    for key, rate in extras:
        if short <= 0:
            break
        if not can_use.get(key):
            continue
        units = min(_avail(player, extra, reserve, key), math.ceil(short / rate))
        payment[key] = units
        short -= units * rate
    if short > 0:
        raise PaymentError(f"cannot pay {amount}: short by {short}")
    return tfm.fill_payments({"payment": payment})["payment"]
