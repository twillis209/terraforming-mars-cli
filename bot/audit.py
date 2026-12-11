"""Override audit: what does playout search do at saved action menus?

For action-menu saves of finished tournament games (generations 4-10), copy the
save into the playout server, clone it, and run SearchChooser.decide on the
mover's live view of the clone without submitting anything. Prints each
position, the candidates, their playout means, the model's ranking and reason,
the pick and whether search overrode the model; then the override rate and the
mean claimed gain when overriding. Needs the playout server
(scripts/playout-server start) and ANTHROPIC_API_KEY.

    .venv/bin/python -m bot.audit --positions 50 --max-cost 1
"""
import argparse
import json
import os
import random
import sys
import time
from functools import partial
from statistics import mean, median

import tfm
from bot import sim
from bot.calibrate import action_saves, finished_games
from bot.context import _status_text
from bot.llm import CostCapReached, LLMChooser
from bot.search import SearchChooser, is_action_menu

HAIKU = "claude-haiku-5-5"


def _fmt(x):
    return "   n/a" if x is None else f"{x:+6.1f}"


def entry(n: int, rec: dict, save_id: int, gen: int, player: dict, s: dict) -> str:
    lines = [f"=== #{n} {rec['game_id']} save {save_id} gen {gen} "
             f"{player.get('color')} ({len(s.get('candidates') or [])} candidates) ===",
             _status_text(player)]
    ranked = s.get("ranked") or []
    lines.append("model order: " + " > ".join(ranked) if ranked else "model order: (none)")
    lines.append(f"model reason: {s.get('reason', '')}")
    means, ses, counts = s.get("means") or [], s.get("ses") or [], s.get("counts") or []
    for i, label in enumerate(s.get("order") or []):
        m = means[i] if i < len(means) else None
        se = ses[i] if i < len(ses) else None
        c = counts[i] if i < len(counts) else 0
        mark = "*" if label == s.get("pick") else " "
        lines.append(f" {mark} {_fmt(m)} se {'n/a' if se is None else f'{se:.1f}'} "
                     f"n {c:>2}  {label}")
    for sk in s.get("skipped") or []:
        lines.append(f"   skipped: {sk}")
    if s.get("error"):
        lines.append(f"   error: {s['error']}")
    gap = gap_se(s)
    lines.append(f"pick: {s.get('pick')} | overrode: {s.get('overrode')}"
                 + (f" | gain {claimed_gain(s):+.1f} VP = {gap:.1f} SE" if gap is not None else "")
                 + f" | {s.get('seconds')} s")
    return "\n".join(lines)


def claimed_gain(s: dict) -> float | None:
    """Pick's mean minus the model's first choice's mean, when search overrode."""
    if not s.get("overrode"):
        return None
    i = s["order"].index(s["pick"])
    return s["means"][i] - s["means"][0]


def gap_se(s: dict) -> float | None:
    """Claimed gain in standard errors of the difference, when search overrode."""
    if not s.get("overrode"):
        return None
    i = s["order"].index(s["pick"])
    se = (s["ses"][0] ** 2 + s["ses"][i] ** 2) ** 0.5
    return claimed_gain(s) / se if se else float("inf")  # identical playouts: se 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--positions", type=int, default=50)
    ap.add_argument("--playouts", type=int, default=16)
    ap.add_argument("--max-cost", type=float, default=1.0, help="USD; stop when reached")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-gap", type=float, default=3.0,
                    help="VP floor for an override, besides 2 SE (SearchChooser min_gap)")
    ap.add_argument("--exclude", action="append", default=[], metavar="TOURNAMENT",
                    help="leave out games from tournaments/TOURNAMENT (repeatable); "
                         "use to sample the same positions as an audit run before it existed")
    ap.add_argument("--out", help="also write one JSON line per position here")
    args = ap.parse_args(argv)

    if not sim._server_up():
        print(f"audit: playout server not reachable at {sim.PLAYOUT_URL}", file=sys.stderr)
        return 1
    # Positions live on the playout server: live views come from it, and the
    # search's currency-checked snapshot must read its database, not the main one.
    os.environ["TFM_BASE_URL"] = sim.PLAYOUT_URL
    sim.game_id_of = partial(sim.game_id_of, db=sim.PLAYOUT_DB)
    sim.snapshot = partial(sim.snapshot, db=sim.PLAYOUT_DB)

    llm = LLMChooser(HAIKU, HAIKU, args.max_cost)
    search = SearchChooser(llm, args.playouts, from_gen=4, min_gap=args.min_gap)
    rng = random.Random(args.seed)
    games = finished_games()
    for name in args.exclude:
        with open(sim.ROOT / "tournaments" / name / "results.jsonl") as f:
            drop = {json.loads(line)["game_id"] for line in f if line.strip()}
        games = [g for g in games if g["game_id"] not in drop]
    rng.shuffle(games)
    con = sim._read(sim.MAIN_DB)
    out = open(args.out, "w") if args.out else None
    rows, skipped, t0 = [], 0, time.monotonic()
    try:
        for rec in games:  # one position per game
            if len(rows) >= args.positions:
                break
            saves = action_saves(con, rec["game_id"])
            if not saves:
                continue
            save_id, gen, _, _ = rng.choice(saves)
            snap = None
            try:
                snap, mover = sim.snapshot_save(rec["game_id"], save_id)
                _, seats = sim.clone(snap)
                tfm._PLAYER_ID = seats[mover]
                player = tfm.get_player()
                if not is_action_menu(player.get("waitingFor")):
                    print(f"skip {rec['game_id']}#{save_id}: not an action menu "
                          f"({tfm.title_of(player.get('waitingFor') or {})!r})", file=sys.stderr)
                    skipped += 1
                    continue
                search.observe(player)
                search.decide(player)
                s = search.last_search
            except CostCapReached as e:
                print(f"audit: stop: {e}", file=sys.stderr)
                break
            except (sim.SimError, SystemExit) as e:
                print(f"skip {rec['game_id']}#{save_id}: {e}", file=sys.stderr)
                skipped += 1
                continue
            finally:
                sim.cleanup(([snap] if snap else []) + list(sim.CLONES))
            if not s:
                print(f"skip {rec['game_id']}#{save_id}: search did not run (one candidate?)",
                      file=sys.stderr)
                skipped += 1
                continue
            rows.append(dict(game_id=rec["game_id"], save_id=save_id, gen=gen,
                             color=player.get("color"),
                             menu=tfm.title_of(player["waitingFor"]), spent=round(llm.spent, 4), search=s))
            print(entry(len(rows), rec, save_id, gen, player, s), flush=True)
            print(flush=True)
            if out:
                out.write(json.dumps(rows[-1]) + "\n")
                out.flush()
            print(f"[{len(rows)}/{args.positions} {time.monotonic() - t0:.0f}s "
                  f"${llm.spent:.3f}]", file=sys.stderr)
    finally:
        con.close()
        if out:
            out.close()

    searched = [r["search"] for r in rows]
    evaluated = [s for s in searched if len(s.get("means") or []) >= 2 and not s.get("error")]
    overrides = [s for s in evaluated if s.get("overrode")]
    gains = [claimed_gain(s) for s in overrides]
    print("=== Summary ===")
    print(f"positions {len(rows)}, skipped {skipped}, with >=2 candidates evaluated "
          f"{len(evaluated)}, errors {sum(1 for s in searched if s.get('error'))}")
    rate = len(overrides) / len(evaluated) if evaluated else 0.0
    print(f"overrides {len(overrides)}/{len(evaluated)} ({rate:.0%}); mean claimed gain "
          + (f"{mean(gains):+.1f} VP" if gains else "n/a")
          + (f", median gap {median(gap_se(s) for s in overrides):.1f} SE" if overrides else ""))
    menus = sorted({r["menu"] for r in rows})
    print(f"menus: {', '.join(menus)}")
    print(f"spend ${llm.spent:.3f}, {time.monotonic() - t0:.0f} s, playouts {args.playouts}, "
          f"min gap {args.min_gap} VP")
    return 0


if __name__ == "__main__":
    sys.exit(main())
