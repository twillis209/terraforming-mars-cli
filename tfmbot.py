#!/usr/bin/env python3
"""Headless bot: plays one seat of a Terraforming Mars game until it ends.

Design: docs/superpowers/specs/2026-12-05-headless-driver-design.md
Exit codes: 0 game over (or --dry-run done); 1 unrecoverable; 2 unknown submit
outcome; 3 cost cap reached.
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import tfm
from bot.aids import AIDS
from bot.choosers import ChooserError, FirstChooser, RandomChooser
from bot.resolve import Unhandled, resolve


class CostCapReached(Exception):  # replaced by bot.llm's when the SDK is present
    pass


try:
    from bot.llm import CostCapReached  # noqa: F811
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent
MAX_REJECTIONS = 2      # retries per pending prompt after a server rejection
SERVER_WAIT = 60.0      # seconds to keep retrying an unreachable server


class ServerUnreachable(Exception):
    pass


def fetch_player():
    """get_player with backoff; raises ServerUnreachable after SERVER_WAIT s."""
    start, delay = time.monotonic(), 1.0
    while True:
        try:
            return tfm.get_player()
        except tfm.TransportError as e:
            if time.monotonic() - start >= SERVER_WAIT:
                raise ServerUnreachable(str(e)) from e
            time.sleep(delay)
            delay = min(delay * 2, 10.0)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Play one seat of a game headlessly.")
    ap.add_argument("--player-id", required=True)
    ap.add_argument("--chooser", choices=("llm", "first", "random", "rule", "sim"), default="llm")
    ap.add_argument("--sim-player", default="flat:16",
                    help="with --chooser sim: flat:N, fairflat:N, uct:BUDGET[:c], learned or plan:N[:Z], plus +buy or +buyall (sim/players.js)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--strong", default="claude-sonnet-5-5")
    ap.add_argument("--cheap", default="claude-haiku-5-5")
    ap.add_argument("--max-cost", type=float, default=10.0, help="USD, per seat")
    ap.add_argument("--prompt", choices=("default", "economy"), default="default",
                    help="system-prompt strategy variant (llm chooser only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="resolve the pending prompt, print the response, don't submit")
    ap.add_argument("--log", help="JSONL log path (default logs/<spectatorId>-<color>.jsonl)")
    ap.add_argument("--poll", type=float, default=2.0, help="seconds between polls")
    ap.add_argument("--aids", type=_aids, default=frozenset(),
                    help=f"comma list of decision-time facts: {','.join(AIDS)}")
    ap.add_argument("--search", action="store_true",
                    help="playout search at the action menu (local server only; "
                         "game needs undoOption=true)")
    ap.add_argument("--playouts", type=int, default=16,
                    help="playouts per candidate with --search (0: rank only)")
    ap.add_argument("--search-from-gen", type=int, default=4,
                    help="first generation searched with --search")
    ap.add_argument("--min-gap", type=float, default=3.0,
                    help="VP a candidate must beat the model's pick by, besides 2 SE, "
                         "for --search to override it")
    ap.add_argument("--search-propose", choices=("rank", "all"),
                    help="candidates: the model ranks a few, or all menu moves "
                         "(default: all with --chooser rule, else rank)")
    ap.add_argument("--search-select", choices=("override", "best"),
                    help="winner: override the first pick only on a clear gap, or best "
                         "playout mean (default: best with --chooser rule, else override)")
    ap.add_argument("--max-candidates", type=int, default=0,
                    help="cap on candidates with --search-propose all (0: no cap)")
    ap.add_argument("--playout-epsilon", type=float,
                    help="playout rule players' chance of a random action "
                         "(default: 0 with --chooser rule, else 0.15)")
    args = ap.parse_args(argv)
    llm = args.chooser == "llm"
    args.search = args.search or args.chooser == "sim"  # same server and save requirements
    if args.playout_epsilon is None:
        args.playout_epsilon = 0.15 if llm else 0.0
    args.search_propose = args.search_propose or ("rank" if llm else "all")
    args.search_select = args.search_select or ("override" if llm else "best")
    return args


def _aids(text):
    names = frozenset(n.strip() for n in text.split(",") if n.strip())
    unknown = names - set(AIDS)
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown aid(s) {', '.join(sorted(unknown))}; "
                                         f"known: {', '.join(AIDS)}")
    return names


def make_chooser(args, prior_spend=0.0):
    if args.chooser == "first":
        return FirstChooser()
    if args.chooser == "random":
        return RandomChooser(args.seed)
    if args.chooser in ("rule", "sim"):
        from bot.rules import RuleChooser
        return RuleChooser(args.seed)
    from bot.llm import LLMChooser  # needs the anthropic SDK (requirements.txt)
    return LLMChooser(args.strong, args.cheap, args.max_cost, prior_spend,
                      prompt=args.prompt, aids=args.aids)


def make_search_chooser(args, prior_spend=0.0):
    chooser = make_chooser(args, prior_spend)
    if args.chooser == "sim":
        from bot.simchooser import SimChooser
        return SimChooser(chooser, args.sim_player, args.seed)
    if not args.search:
        return chooser
    from bot.search import SearchChooser
    return SearchChooser(chooser, args.playouts, args.search_from_gen,
                         min_gap=args.min_gap, propose=args.search_propose,
                         select=args.search_select, max_candidates=args.max_candidates,
                         epsilon=args.playout_epsilon)


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def is_local(url):
    return urllib.parse.urlparse(url).hostname in LOCAL_HOSTS


def log_path(args, player):
    if args.log:
        return Path(args.log)
    return ROOT / "logs" / f"{player.get('spectatorId', 'game')}-{player.get('color', 'seat')}.jsonl"


def bot_version():
    """The commit this bot runs, `-dirty` if its files were changed since. Games are only
    comparable between equal versions, so every log record carries it."""
    try:
        r = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return "unknown"
    return r.stdout.strip() or "unknown"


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


def prompt_key(player):
    """Identity of the pending prompt. The server mints a new requestId for every
    input it sets, so two identical-looking menus are still told apart."""
    if player.get("requestId"):
        return "req:" + str(player["requestId"])
    return json.dumps(player.get("waitingFor"), sort_keys=True)


def log_unrecorded_cost(log, player, cost):
    """Spend from a resolve pass that produced no decisions (it failed), so
    prior_spend still counts it after a restart."""
    if cost > 0:
        with log.open("a") as fh:
            fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "gen": player.get("generation"), "kind": "unrecorded-cost",
                                 "cost": cost}) + "\n")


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
                   "cache_read_tokens": d.cache_read_tokens, "cost": d.cost,
                   "fallback": q.kind.startswith("fallback:")}
            rec.update(extra or {})
            fh.write(json.dumps(rec) + "\n")


def log_search(log, player, search, cost=0.0):
    """A search with no submitted decision of its own (it deferred, or the server
    rejected its move): its log fields and any spend it left unrecorded."""
    with log.open("a") as fh:
        fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "gen": player.get("generation"), "kind": "search",
                             "cost": cost, "search": search}) + "\n")


def final_report(player):
    print("\n=== Game over ===")
    for pl in player.get("players", []):
        vp = (pl.get("victoryPointsBreakdown") or {}).get("total", "?")
        print(f"  {pl.get('name')} ({pl.get('color')}): {vp} VP, TR {pl.get('terraformRating')}")


def main(argv=None):
    args = parse_args(argv)
    if args.search and not is_local(tfm.base_url()):
        # Search reads the server's SQLite file: only a local server will do.
        print(f"bot: STOP: --search needs a localhost server, not {tfm.base_url()}",
              file=sys.stderr)
        return 1
    tfm._PLAYER_ID = args.player_id
    try:
        player = fetch_player()
    except ServerUnreachable as e:
        print(f"bot: STOP: server unreachable: {e}", file=sys.stderr)
        return 1
    options = player.get("gameOptions") or (player.get("game") or {}).get("gameOptions") or {}
    undo = options.get("undoOption")
    if args.search and undo is not True:
        # Without undo saves the snapshot is stale after a turn's first action, so
        # search would quietly degrade to ranking only.
        print(f"bot: STOP: --search needs a game created with --set undoOption=true "
              f"(this game's undoOption is {undo})", file=sys.stderr)
        return 1
    args.version = bot_version()
    log = log_path(args, player)
    log.parent.mkdir(parents=True, exist_ok=True)
    chooser = make_search_chooser(args, prior_spend(log))
    print(f"bot: seat {player.get('color')} | chooser {args.chooser}"
          f"{' + search' if args.search else ''} | version {args.version} | log {log}", flush=True)
    try:
        return play(args, chooser, log, player)
    except ServerUnreachable as e:
        print(f"bot: STOP: server unreachable: {e}", file=sys.stderr)
        return 1


def play(args, chooser, log, player):
    current, rejections, note = None, 0, ""
    while True:
        if player.get("phase") == "end":
            final_report(player)
            return 0
        if not tfm.has_actionable_input(player):
            time.sleep(args.poll)
            player = fetch_player()
            continue
        key = prompt_key(player)
        if key != current:
            current, rejections, note = key, 0, ""
        spent_before = getattr(chooser, "spent", 0.0)
        searched = None
        try:
            if hasattr(chooser, "observe"):
                chooser.observe(player)
            if hasattr(chooser, "decide") and rejections == 0:
                found = chooser.decide(player, note, args.aids)
                if found is not None:
                    (response, decisions), searched = found, chooser.last_search
                elif chooser.last_search:  # search ran but deferred: keep its record
                    log_search(log, player, chooser.last_search,
                               chooser.spent - spent_before)
                    spent_before = chooser.spent
            if searched is None:
                response, decisions = resolve(player["waitingFor"], player, chooser, note,
                                              args.aids)
        except (CostCapReached, Unhandled, ChooserError) as e:
            # A failed pass returns no decisions; log its spend so restarts count it.
            log_unrecorded_cost(log, player, getattr(chooser, "spent", 0.0) - spent_before)
            detail = f" (title: {tfm.title_of(e.node)!r})" if isinstance(e, Unhandled) else ""
            print(f"bot: STOP: {e}{detail}", file=sys.stderr)
            return 3 if isinstance(e, CostCapReached) else 1
        extra = {"version": args.version, "player": args.sim_player if args.chooser == "sim" else args.chooser,
                 "retry": rejections, "dry_run": args.dry_run,
                 "prompt": args.prompt, "aids": sorted(args.aids)}
        if searched is not None:  # the search's fields ride on its rank row only
            record(log, player, decisions[:1], {**extra, "search": searched})
            record(log, player, decisions[1:], extra)
        else:
            record(log, player, decisions, extra)
        if args.dry_run:
            print(json.dumps(response, indent=2))
            return 0
        result = tfm.submit_response(response, pre=player)
        if result.status == "unknown":
            # The move may or may not have landed: look before doing anything.
            try:
                player = fetch_player()
            except ServerUnreachable as e:
                print(f"bot: STOP: {result.message}; then server unreachable: {e}",
                      file=sys.stderr)
                return 2  # outcome of the last move is unknown
            if prompt_key(player) != key:
                continue
            result = tfm.submit_response(response, pre=player)
            if result.status == "unknown":
                print(f"bot: STOP: {result.message}", file=sys.stderr)
                return 2
        if result.status == "rejected":
            if searched is not None:
                log_search(log, player, {**searched, "error": "rejected",
                                         "message": result.message})
            rejections += 1
            if rejections > MAX_REJECTIONS:
                print(f"bot: STOP: move rejected {rejections} times; last: {result.message}",
                      file=sys.stderr)
                return 1
            print(f"bot: rejected ({result.message}); retry {rejections}/{MAX_REJECTIONS}",
                  flush=True)
            note = f"Previous attempt was rejected by the server: {result.message}"
            player = fetch_player()
            continue
        player = result.player or fetch_player()

if __name__ == "__main__":
    sys.exit(main())
