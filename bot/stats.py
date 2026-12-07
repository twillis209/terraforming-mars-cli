"""Tournament statistics: mirrored pairs -> summary -> text report.

Side "A" is always the --a configuration, whichever seat it sat in. A pair
(one deal, two games with seats swapped) counts only when both games finished
cleanly; its score is A's VP minus B's VP summed over the two games.
"""
import math
import statistics

# Two-sided 95% t quantiles (0.975) for df 1..30; 1.96 beyond.
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
        2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
        2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


def t975(df):
    return T975[df - 1] if 1 <= df <= len(T975) else 1.96


def pairs(records):
    """Split records by deal into (complete, incomplete) dicts of game lists."""
    by_deal = {}
    for r in records:
        by_deal.setdefault(r["deal"], []).append(r)
    complete, incomplete = {}, {}
    for deal, games in sorted(by_deal.items()):
        numbers = {g["game"] for g in games}
        ok = numbers == {1, 2} and not any(g.get("failure") for g in games)
        (complete if ok else incomplete)[deal] = sorted(games, key=lambda g: g["game"])
    return complete, incomplete


def _vp(game, side):
    return next(s["vp"] for s in game["seats"] if s["side"] == side)


def _interval(values):
    if len(values) < 2:
        return None
    m = statistics.mean(values)
    half = t975(len(values) - 1) * statistics.stdev(values) / math.sqrt(len(values))
    return (m - half, m + half)


def _uneven(a, b):
    hi, lo = max(a, b), min(a, b)
    return hi >= 2 and hi > 1.5 * lo


def summarize(records):
    complete, incomplete = pairs(records)
    diffs = [sum(_vp(g, "A") - _vp(g, "B") for g in games) for games in complete.values()]
    games = {"A": 0, "B": 0, "tie": 0}
    pair_wins = {"A": 0, "B": 0, "tie": 0}
    for gs, d in zip(complete.values(), diffs):
        for g in gs:
            games[g["winner"]] += 1
        pair_wins["A" if d > 0 else "B" if d < 0 else "tie"] += 1
    failures = {"A": 0, "B": 0, "both": 0}
    reasons = []
    for r in records:
        if not r.get("failure"):
            continue
        blame = set(r.get("blame") or [])
        if blame == {"A", "B"}:
            failures["both"] += 1
        elif blame:
            failures[blame.pop()] += 1
        reasons.append(f"deal {r['deal']} game {r['game']}: {r['failure']}")
    cost = {"A": 0.0, "B": 0.0}
    for r in records:
        for s in r["seats"]:
            cost[s["side"]] += s.get("cost") or 0.0
    total = cost["A"] + cost["B"]
    ci = _interval(diffs)
    counts = _counter_means(complete)
    return {
        "pairs_complete": len(complete), "pairs_incomplete": len(incomplete),
        "games": games, "pair_wins": pair_wins,
        "mean_pair_diff": statistics.mean(diffs) if diffs else None,
        "ci_pair": ci,
        "mean_game_diff": statistics.mean(diffs) / 2 if diffs else None,
        "ci_game": (ci[0] / 2, ci[1] / 2) if ci else None,
        "failures": failures, "failure_reasons": reasons,
        "uneven_failures": _uneven(failures["A"], failures["B"]),
        "cost": {"total": total, "A": cost["A"], "B": cost["B"],
                 "per_game": total / len(records) if records else 0.0},
        "counters": counts,
    }


def _flat(c):
    out = {k: v for k, v in c.items() if k != "sp"}
    for name, n in (c.get("sp") or {}).items():
        out[f"sp:{name}"] = n
    return out


def _counter_means(complete):
    """Mean of each play counter per side, over complete-pair games that recorded them."""
    rows = {"A": [], "B": []}
    games = 0
    for gs in complete.values():
        for g in gs:
            if all(s.get("counters") for s in g["seats"]):
                games += 1
                for s in g["seats"]:
                    rows[s["side"]].append(_flat(s["counters"]))
    keys = sorted({k for side in rows.values() for r in side for k in r},
                  key=lambda k: (k.startswith("sp:"), k))
    means = {}
    for side, rs in rows.items():
        means[side] = {}
        for k in keys:
            vals = [r.get(k, 0 if k.startswith("sp:") else None) for r in rs]
            vals = [v for v in vals if v is not None]
            means[side][k] = statistics.mean(vals) if vals else None
    return {"A": means["A"], "B": means["B"], "games": games}


def format_report(s, a_name, b_name):
    a, b = f"A = {a_name}", f"B = {b_name}"
    lines = [f"=== Tournament: {a}  vs  {b} ===",
             f"Pairs complete: {s['pairs_complete']}   incomplete: {s['pairs_incomplete']}"]
    g, p = s["games"], s["pair_wins"]
    lines.append(f"Games won: A {g['A']}, B {g['B']}, tied {g['tie']} "
                 f"(of {2 * s['pairs_complete']})")
    lines.append(f"Pairs won on total VP: A {p['A']}, B {p['B']}, tied {p['tie']}")
    if s["mean_pair_diff"] is None:
        lines.append("VP difference: no complete pairs")
    elif s["ci_pair"] is None:
        lines.append(f"VP difference (A - B) per game: {s['mean_game_diff']:+.1f} "
                     "(need 2+ pairs for an interval)")
    else:
        lo, hi = s["ci_game"]
        lines.append(f"VP difference (A - B) per game: {s['mean_game_diff']:+.1f}, "
                     f"95% interval {lo:+.1f} to {hi:+.1f}")
        if lo <= 0 <= hi:
            lines.append("  -> no detectable difference at this sample size")
        else:
            lines.append(f"  -> {'A' if lo > 0 else 'B'} is stronger")
    f = s["failures"]
    lines.append(f"Failed games: blamed on A {f['A']}, on B {f['B']}, on both {f['both']}")
    if s["uneven_failures"]:
        lines.append("  WARNING: failures are uneven between sides; dropping them "
                     "may bias the result")
    for r in s["failure_reasons"]:
        lines.append(f"  {r}")
    cn = s.get("counters") or {}
    if cn.get("games"):
        lines.append(f"Play counters (means over {cn['games']} games):")
        fmt = lambda v: "-" if v is None else f"{v:.1f}"  # noqa: E731
        for k in cn["A"]:
            lines.append(f"  {k:<22} A {fmt(cn['A'][k]):>6}   B {fmt(cn['B'].get(k)):>6}")
    c = s["cost"]
    lines.append(f"Spend: ${c['total']:.2f} total (A ${c['A']:.2f}, B ${c['B']:.2f}), "
                 f"${c['per_game']:.2f} per game")
    return "\n".join(lines)
