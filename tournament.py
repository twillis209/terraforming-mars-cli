#!/usr/bin/env python3
"""Play two bot configurations against each other over mirrored deals.

Design: docs/superpowers/specs/2026-12-05-tournament-design.md
Each deal is played twice with seats swapped (game 2 is a clone of game 1's
start). Results go to <out>/results.jsonl; rerunning resumes. Exit 0 when
--deals complete pairs exist, 1 when stopped early.
"""
import argparse
import json
import signal
import sys
import time
from pathlib import Path

from bot.match import Game, MatchError, create_pair, load_configs
from bot.stats import format_report, pairs, summarize
from tfmbot import prior_spend

ROOT = Path(__file__).resolve().parent
POLL = 2.0
FREE_CHOOSERS = {"random", "first", "rule", "sim"}


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--a", required=True, help="configuration name (side A)")
    ap.add_argument("--b", required=True, help="configuration name (side B)")
    ap.add_argument("--deals", type=int, required=True, help="target complete pairs")
    ap.add_argument("--parallel", type=int, default=8, help="games in flight")
    ap.add_argument("--poll", type=float, default=0.5,
                    help="seconds between a waiting seat's server polls")
    ap.add_argument("--max-cost", type=float, default=30.0,
                    help="USD cap for the whole run directory, across resumes")
    ap.add_argument("--seat-cost", type=float, default=3.0, help="USD cap per seat")
    ap.add_argument("--out", help="run directory (default tournaments/<A>-vs-<B>)")
    ap.add_argument("--game-timeout", type=float, default=3600.0, help="seconds")
    ap.add_argument("--configs", default=str(ROOT / "tournament-configs.json"))
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="tfm.py create option for both games of every deal (repeatable), "
                         "e.g. undoOption=true for search seats")
    return ap.parse_args(argv)


def is_free(flags):
    return any(a == "--chooser" and b in FREE_CHOOSERS for a, b in zip(flags, flags[1:]))


def load_records(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class Run:
    def __init__(self, args, configs):
        self.args, self.configs = args, configs
        self.names = {"A": args.a, "B": args.b}
        self.dir = Path(args.out or ROOT / "tournaments" / f"{args.a}-vs-{args.b}")
        self.results = self.dir / "results.jsonl"
        self.records = load_records(self.results)
        self.queue, self.running = [], []
        self.pending = {}      # deal -> games not yet recorded
        self.failed_pairs = 0  # this launch
        # Worst-case spend for one game: seat cap per paid seat.
        self.game_worst = args.seat_cost * sum(
            0 if is_free(configs[n]) else 1 for n in (args.a, args.b))

    # -- bookkeeping -------------------------------------------------------
    def spent(self):
        return sum(prior_spend(p) for p in self.dir.glob("*.jsonl") if p != self.results)

    def cap_ok(self, games=1):
        """Room under the cap for `games` more games on top of those running."""
        worst = self.game_worst * (len(self.running) + games)
        return self.spent() + worst <= self.args.max_cost

    def complete(self):
        return len(pairs(self.records)[0])

    def save(self, record):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.records.append(record)
        with self.results.open("a") as fh:
            fh.write(json.dumps(record) + "\n")
        left = self.pending.get(record["deal"])
        if left is not None:
            left.discard(record["game"])
            if not left:
                del self.pending[record["deal"]]
                if record["deal"] not in pairs(self.records)[0]:
                    self.failed_pairs += 1
        g = record
        status = g["failure"] or f"winner {g['winner']}"
        vps = ", ".join(f"{s['side']} {s['vp']}" for s in g["seats"])
        print(f"deal {g['deal']} game {g['game']}: {status} ({vps})", flush=True)

    def next_deal(self):
        seen = [r["deal"] for r in self.records] + list(self.pending)
        return max(seen) + 1 if seen else 0

    # -- scheduling --------------------------------------------------------
    def new_deal(self):
        deal = self.next_deal()
        self.pending[deal] = {1, 2}
        try:
            orig, clone = create_pair(self.args.set) if self.args.set else create_pair()
        except MatchError as e:
            for n in (1, 2):
                self.save({"deal": deal, "game": n, "game_id": None, "orig_id": None,
                           "seats": [], "winner": None, "wall_s": 0.0,
                           "failure": str(e), "blame": []})
            return
        a = self.args
        for n, game, sides in ((1, orig, ["A", "B"]), (2, clone, ["B", "A"])):
            self.queue.append(Game(deal, n, game, orig["id"], sides, self.names,
                                   self.configs, self.dir, a.seat_cost, poll=a.poll))

    def reap(self):
        for g in list(self.running):
            crashed = g.crashed()
            if crashed and not g.poll():
                # One seat died; its opponent would wait for it until the timeout.
                g.kill()
                self.running.remove(g)
                self.save(g.record(culprits=crashed))
            elif g.poll():
                self.running.remove(g)
                self.save(g.record())
            elif g.elapsed() > self.args.game_timeout:
                g.kill()
                self.running.remove(g)
                self.save(g.record(timed_out=True))

    def stop_all(self, reason):
        for g in self.queue + self.running:
            g.kill()
            if g.procs:
                self.save(g.record(failure=reason))
            else:
                self.pending.pop(g.deal, None)
        self.queue, self.running = [], []

    def play(self):
        target = self.args.deals
        while self.complete() < target:
            self.reap()
            if self.failed_pairs > target:
                return f"stopped: {self.failed_pairs} failed pairs this launch (limit {target})"
            need = target - self.complete() - len(self.pending)
            if not self.queue and need > 0 and self.cap_ok(2):  # room for both games
                self.new_deal()
            while self.queue and len(self.running) < self.args.parallel and self.cap_ok():
                g = self.queue.pop(0)
                g.start()
                self.running.append(g)
            if not self.running and not self.cap_ok(1 if self.queue else 2):
                self.stop_all("cost cap")
                return (f"stopped: cost cap. Spent ${self.spent():.2f} of cap "
                        f"${self.args.max_cost:.2f}; a game may cost up to "
                        f"${self.game_worst:.2f}. Rerun with a higher --max-cost to continue.")
            if self.complete() < target:
                time.sleep(POLL)
        return None


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv=None):
    args = parse_args(argv)
    # Background jobs of a non-interactive shell start with SIGINT ignored;
    # restore it, and treat SIGTERM the same, so runs always stop cleanly.
    signal.signal(signal.SIGINT, _interrupt)
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        configs = load_configs(args.configs)
        for name in (args.a, args.b):
            if name not in configs:
                raise MatchError(f"unknown configuration {name!r}; known: {', '.join(configs)}")
    except MatchError as e:
        print(f"tournament: {e}", file=sys.stderr)
        return 1
    run = Run(args, configs)
    stopped = None
    if not args.report_only:
        print(f"tournament: {args.a} vs {args.b}, target {args.deals} pairs, "
              f"dir {run.dir}, spent so far ${run.spent():.2f} of ${args.max_cost:.2f}",
              flush=True)
        try:
            stopped = run.play()
        except KeyboardInterrupt:
            stopped = "stopped: interrupted"
        finally:
            # Never leave seat processes running (and spending) behind us.
            run.stop_all("interrupted" if stopped is None or "interrupted" in stopped
                         else "aborted")
    print()
    print(format_report(summarize(run.records), args.a, args.b))
    if stopped:
        print(f"\ntournament: {stopped}", file=sys.stderr)
        return 1
    return 0 if run.complete() >= args.deals else 1


if __name__ == "__main__":
    sys.exit(main())
