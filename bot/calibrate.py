"""Calibration: do rule-player playouts predict real outcomes?

For action-menu saves of finished tournament games (generations 4-10), the
predicted mover margin is the mean of N unforced playouts from the save; the
actual margin is the mover's final VP minus the opponent's in the results record.
Prints n, Pearson correlation, mean error and mean absolute error per generation
band. Needs the playout server: scripts/playout-server start.

    .venv/bin/python -m bot.calibrate --games 60 --per-game 4
"""
import argparse
import glob
import json
import math
import random
import sqlite3
import sys
import time
from statistics import correlation, mean

from bot import sim

BANDS = [("4-5", 4, 5), ("6-7", 6, 7), ("8-10", 8, 10), ("6-10", 6, 10), ("all", 4, 10)]


def finished_games() -> list[dict]:
    recs = []
    for path in sorted(glob.glob(str(sim.ROOT / "tournaments/*/results.jsonl"))):
        with open(path) as f:
            recs += [json.loads(line) for line in f if line.strip()]
    return [r for r in recs if not r.get("failure") and len(r["seats"]) == 2]


def action_saves(con: sqlite3.Connection, game_id: str) -> list[tuple[int, int, str, dict]]:
    """(save_id, generation, activePlayer, {player id: colour}) of action-menu saves
    in generations 4-10."""
    rows = con.execute("SELECT save_id, game FROM games WHERE game_id = ? ORDER BY save_id",
                       (game_id,)).fetchall()
    out = []
    for save_id, blob in rows:
        g = json.loads(blob)
        if g.get("phase") == "action" and 4 <= g.get("generation", 0) <= 10:
            out.append((save_id, g["generation"], g["activePlayer"],
                        {p["id"]: p["color"] for p in g["players"]}))
    return out


def spread(saves: list, k: int, rng: random.Random) -> list:
    """k saves, one at random from each of k equal slices of the game's saves."""
    if len(saves) <= k:
        return list(saves)
    edges = [round(i * len(saves) / k) for i in range(k + 1)]
    return [saves[rng.randrange(edges[i], edges[i + 1])] for i in range(k)]


def table(rows: list[dict]) -> str:
    lines = [f"{'gens':<6}{'n':>5}{'r':>8}{'mean err':>10}{'MAE':>8}"
             f"{'mean pred':>11}{'mean act':>10}"]
    for name, lo, hi in BANDS:
        sel = [r for r in rows if lo <= r["gen"] <= hi]
        if not sel:
            lines.append(f"{name:<6}{0:>5}")
            continue
        pred = [r["pred"] for r in sel]
        act = [r["actual"] for r in sel]
        err = [p - a for p, a in zip(pred, act)]
        try:
            rho = f"{correlation(pred, act):.2f}"
        except Exception:  # too few points or constant input
            rho = "n/a"
        lines.append(f"{name:<6}{len(sel):>5}{rho:>8}{mean(err):>+10.1f}"
                     f"{mean(abs(e) for e in err):>8.1f}{mean(pred):>+11.1f}{mean(act):>+10.1f}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--games", type=int, default=60)
    ap.add_argument("--per-game", type=int, default=4)
    ap.add_argument("--playouts", type=int, default=16)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", help="also write one JSON line per position here")
    args = ap.parse_args(argv)

    rng = random.Random(args.seed)
    games = finished_games()
    games = rng.sample(games, min(args.games, len(games)))
    con = sim._read(sim.MAIN_DB)
    out = open(args.out, "w") if args.out else None
    rows, skipped, t0 = [], 0, time.monotonic()
    try:
        for gi, rec in enumerate(games, 1):
            vp = {s["color"]: s["vp"] for s in rec["seats"]}
            for save_id, gen, active, colours in spread(
                    action_saves(con, rec["game_id"]), args.per_game, rng):
                mine = colours[active]
                actual = vp[mine] - max(v for c, v in vp.items() if c != mine)
                snap = None
                try:
                    snap, mover = sim.snapshot_save(rec["game_id"], save_id)
                    [(pred, se, count)] = sim.evaluate(snap, mover, [None], args.playouts,
                                                       workers=args.workers)
                except sim.SimError as e:
                    print(f"skip {rec['game_id']}#{save_id}: {e}", file=sys.stderr)
                    skipped += 1
                    continue
                finally:
                    sim.cleanup(([snap] if snap else []) + list(sim.CLONES))
                if count == 0 or math.isnan(pred):
                    skipped += 1
                    continue
                row = dict(game_id=rec["game_id"], save_id=save_id, gen=gen, color=mine,
                           pred=pred, se=se, count=count, actual=actual)
                rows.append(row)
                if out:
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                print(f"[{gi}/{len(games)} {time.monotonic() - t0:.0f}s] {rec['game_id']}#{save_id}"
                      f" gen {gen}: pred {pred:+.1f} (se {se:.1f}, n {count}) actual {actual:+d}",
                      file=sys.stderr)
    finally:
        con.close()
        if out:
            out.close()
    print(table(rows))
    print(f"positions {len(rows)}, skipped {skipped}, games {len(games)}, "
          f"playouts {args.playouts}, {time.monotonic() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
