#!/usr/bin/env python3
"""Headless bot: plays one seat of a Terraforming Mars game until it ends.

Design: docs/superpowers/specs/2026-12-05-headless-driver-design.md
Exit codes: 0 game over (or --dry-run done); 1 unrecoverable; 2 unknown submit
outcome; 3 cost cap reached.
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import tfm
from bot.choosers import ChooserError, FirstChooser, RandomChooser
from bot.resolve import Unhandled, resolve


class CostCapReached(Exception):  # replaced by bot.llm's when the SDK is present
    pass


try:
    from bot.llm import CostCapReached  # noqa: F811
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Play one seat of a game headlessly.")
    ap.add_argument("--player-id", required=True)
    ap.add_argument("--chooser", choices=("llm", "first", "random"), default="llm")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--strong", default="claude-sonnet-5-5")
    ap.add_argument("--cheap", default="claude-haiku-5-5")
    ap.add_argument("--max-cost", type=float, default=10.0, help="USD, per seat")
    ap.add_argument("--dry-run", action="store_true",
                    help="resolve the pending prompt, print the response, don't submit")
    ap.add_argument("--log", help="JSONL log path (default logs/<spectatorId>-<color>.jsonl)")
    ap.add_argument("--poll", type=float, default=2.0, help="seconds between polls")
    return ap.parse_args(argv)


def make_chooser(args, prior_spend=0.0):
    if args.chooser == "first":
        return FirstChooser()
    if args.chooser == "random":
        return RandomChooser(args.seed)
    from bot.llm import LLMChooser  # needs the anthropic SDK (requirements.txt)
    return LLMChooser(args.strong, args.cheap, args.max_cost, prior_spend)


def log_path(args, player):
    if args.log:
        return Path(args.log)
    return ROOT / "logs" / f"{player.get('spectatorId', 'game')}-{player.get('color', 'seat')}.jsonl"


def prior_spend(path):
    if not path.exists():
        return 0.0
    total = 0.0
    for line in path.read_text().splitlines():
        try:
            total += float(json.loads(line).get("cost", 0) or 0)
        except (json.JSONDecodeError, AttributeError, ValueError):
            continue
    return total


def short(text, n=60):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def record(log, player, decisions, extra=None):
    """Console line + JSONL record per decision."""
    gen = player.get("generation")
    with log.open("a") as fh:
        for q, d, path in decisions:
            chosen = [q.labels[i] for i in d.indices]
            print(f"gen {gen} | {short(q.title, 40)} | {d.model} | "
                  f"{short('; '.join(chosen) or '(none)')} | \"{short(d.reason, 70)}\"",
                  flush=True)
            rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "gen": gen, "phase": player.get("phase"), "path": list(path),
                   "kind": q.kind, "tier": q.tier, "model": d.model,
                   "labels": q.labels, "indices": d.indices, "reason": d.reason,
                   "input_tokens": d.input_tokens, "output_tokens": d.output_tokens,
                   "cache_read_tokens": d.cache_read_tokens, "cost": d.cost}
            rec.update(extra or {})
            fh.write(json.dumps(rec) + "\n")


def final_report(player):
    print("\n=== Game over ===")
    for pl in player.get("players", []):
        vp = (pl.get("victoryPointsBreakdown") or {}).get("total", "?")
        print(f"  {pl.get('name')} ({pl.get('color')}): {vp} VP, TR {pl.get('terraformRating')}")


def main(argv=None):
    args = parse_args(argv)
    tfm._PLAYER_ID = args.player_id
    player = tfm.get_player()
    log = log_path(args, player)
    log.parent.mkdir(parents=True, exist_ok=True)
    chooser = make_chooser(args, prior_spend(log))
    print(f"bot: seat {player.get('color')} | chooser {args.chooser} | log {log}", flush=True)

    while True:
        if player.get("phase") == "end":
            final_report(player)
            return 0
        if not tfm.has_actionable_input(player):
            time.sleep(args.poll)
            player = tfm.get_player()
            continue
        try:
            if hasattr(chooser, "observe"):
                chooser.observe(player)
            response, decisions = resolve(player["waitingFor"], player, chooser)
        except CostCapReached as e:
            print(f"bot: STOP: {e}", file=sys.stderr)
            return 3
        except Unhandled as e:
            print(f"bot: STOP: {e} (title: {tfm.title_of(e.node)!r})", file=sys.stderr)
            return 1
        except ChooserError as e:
            print(f"bot: STOP: {e}", file=sys.stderr)
            return 1
        record(log, player, decisions)
        if args.dry_run:
            print(json.dumps(response, indent=2))
            return 0
        result = tfm.submit_response(response, pre=player)
        if result.status == "rejected":
            print(f"bot: STOP: move rejected: {result.message}", file=sys.stderr)
            return 1
        if result.status == "unknown":
            print(f"bot: STOP: {result.message}", file=sys.stderr)
            return 2
        player = result.player or tfm.get_player()


if __name__ == "__main__":
    sys.exit(main())
