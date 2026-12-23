"""Tournament plumbing: configurations, mirrored game pairs, one game's seats.

A deal is an original game plus a clone of its starting state
(`clonedGamedId`), so both games deal the same corporations and cards per seat.
"""
import contextlib
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import tfm
from tfmbot import prior_spend

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = {"--player-id", "--log", "--max-cost"}


class MatchError(Exception):
    pass


def load_configs(path):
    """{name: [tfmbot flags]} from a JSON file; the harness owns FORBIDDEN flags."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise MatchError(f"cannot read configurations {path}: {e}") from e
    if not isinstance(data, dict):
        raise MatchError(f"{path}: expected an object of name -> flag list")
    for name, flags in data.items():
        if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
            raise MatchError(f"configuration {name!r}: flags must be a list of strings")
        bad = FORBIDDEN.intersection(f.split("=")[0] for f in flags)
        if bad:
            raise MatchError(f"configuration {name!r} may not set {', '.join(sorted(bad))}")
    return data


def _create(args):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return tfm.cmd_create(args)
    except SystemExit as e:
        raise MatchError(f"game creation failed: {e}") from e


def _player(player_id):
    tfm._PLAYER_ID = player_id
    try:
        return tfm.get_player()
    except tfm.TransportError as e:
        raise MatchError(f"cannot read player {player_id}: {e}") from e


def _corp_offer(player_id):
    options = (_player(player_id).get("waitingFor") or {}).get("options") or []
    return [c["name"] for c in (options[0].get("cards") or [])] if options else []


def create_pair(sets=()):
    """Create an original game and its clone; check they deal the same corporations.
    `sets` are tfm.py create `--set KEY=VALUE` strings, applied to both games."""
    extra = [a for s in sets for a in ("--set", s)]
    orig = _create(["--players", "2", *extra])
    clone = _create(["--players", "2", *extra, "--set", f"clonedGamedId={orig['id']}"])
    for po, pc in zip(orig["players"], clone["players"]):
        a, b = _corp_offer(po["id"]), _corp_offer(pc["id"])
        if a != b or not a:
            raise MatchError(f"clone-mismatch: {po['color']} offered {a} vs {b}")
    return orig, clone


CITY_TILES, GREENERY_TILE = (2, 3), 0   # TileType: city, capital; greenery


def _log_counts(log_path):
    """(cards bought, standard projects by name) from a seat's JSONL log, or (None, None)."""
    try:
        lines = [json.loads(x) for x in Path(log_path).read_text().splitlines() if x.strip()]
    except (OSError, json.JSONDecodeError):
        return None, None
    bought, sp = 0, {}
    for x in lines:
        path, kind = x.get("path") or [], x.get("kind", "")
        chosen = [x["labels"][i] for i in x.get("indices", []) if i < len(x.get("labels", []))]
        if path and "to buy" in path[-1] and kind in ("card", "initialCards:initial_cards_to_buy"):
            bought += len(chosen)
        elif kind == "projectCard" and path and path[-1].startswith("Standard projects"):
            for label in chosen:
                name = label.split(" (cost")[0].replace(":SP", "")
                sp[name] = sp.get(name, 0) + 1
        elif kind == "buy":
            # A searched buy (sim chooser); the opening's row includes the corporation.
            bought += len(chosen) - (0 if path and "to buy" in path[0] else 1)
        elif kind == "rank" and x.get("model") == "sim":
            # The sim chooser logs one whole-move pick, labelled "Standard projects: NAME:SP (cost N)".
            for label in chosen:
                if label.startswith("Standard projects: "):
                    name = label[len("Standard projects: "):].split(" (cost")[0].replace(":SP", "")
                    sp[name] = sp.get(name, 0) + 1
    return bought, sp


def counters(view, color, log_path):
    """What one seat did over the game, from the final state and its log."""
    tiles = [s.get("tileType") for s in view.get("spaces", []) if s.get("color") == color]
    pl = next((p for p in view.get("players", []) if p.get("color") == color), {})
    bought, sp = _log_counts(log_path)
    return {
        "cities": sum(1 for t in tiles if t in CITY_TILES),
        "greeneries": sum(1 for t in tiles if t == GREENERY_TILE),
        "cards_played": max(0, len(pl.get("tableau") or []) - 1),  # minus the corporation
        "milestones": sum(1 for m in view.get("milestones") or [] if m.get("color") == color),
        "awards_funded": sum(1 for a in view.get("awards") or [] if a.get("color") == color),
        "cards_bought": bought,
        "sp": sp,
    }


class Game:
    """One game: two tfmbot.py processes, one per seat (red first, then green)."""

    def __init__(self, deal, number, game, orig_id, sides, names, configs, run_dir,
                 seat_cost, python=sys.executable, poll=2.0):
        self.deal, self.number, self.game, self.orig_id = deal, number, game, orig_id
        self.sides = sides            # side per seat index, e.g. ["B", "A"]
        self.names = names            # side -> configuration name
        self.configs, self.run_dir = configs, Path(run_dir)
        self.seat_cost, self.python, self.poll_s = seat_cost, python, poll
        self.procs, self.started = [], None

    def _path(self, seat, ext):
        return self.run_dir / f"{self.game['id']}-{seat['color']}.{ext}"

    def start(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.started = time.monotonic()
        for seat, side in zip(self.game["players"], self.sides):
            cmd = [self.python, str(ROOT / "tfmbot.py"), "--player-id", seat["id"],
                   "--log", str(self._path(seat, "jsonl")),
                   "--max-cost", str(self.seat_cost), "--poll", str(self.poll_s),
                   *self.configs[self.names[side]]]  # config flags last: they may override
            out = self._path(seat, "out").open("w")
            self.procs.append(subprocess.Popen(cmd, cwd=ROOT, stdout=out,
                                               stderr=subprocess.STDOUT))
            out.close()

    def elapsed(self):
        return time.monotonic() - self.started if self.started else 0.0

    def poll(self):
        return bool(self.procs) and all(p.poll() is not None for p in self.procs)

    def crashed(self):
        """Sides whose seat process has exited with an error."""
        return sorted(side for side, p in zip(self.sides, self.procs)
                      if p.poll() not in (None, 0))

    def kill(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
        for p in self.procs:
            p.wait()

    def spend(self):
        return sum(prior_spend(self._path(s, "jsonl")) for s in self.game["players"])

    def record(self, timed_out=False, failure=None, culprits=None):
        seats, exits = [], {}
        for seat, side, proc in zip(self.game["players"], self.sides, self.procs):
            code = proc.returncode
            exits[side] = code
            seats.append({"side": side, "config": self.names[side], "color": seat["color"],
                          "player_id": seat["id"], "exit": code, "vp": None, "tr": None,
                          "mc": None, "cost": prior_spend(self._path(seat, "jsonl"))})
        blame = []
        if failure is None and culprits:
            blame = sorted(culprits)
            failure = "; ".join(f"exit {exits[side]} ({side})" for side in blame)
        if failure is None and timed_out:
            blame = sorted(self.sides[i] for i, p in enumerate(self.procs)
                           if p.returncode is None or p.returncode < 0)
            failure = f"timeout: {', '.join(blame) or 'none'} still running"
        if failure is None:
            bad = [(s["side"], s["exit"]) for s in seats if s["exit"] != 0]
            if bad:
                blame = sorted(side for side, _ in bad)
                failure = "; ".join(f"exit {c} ({side})" for side, c in bad)
        if failure is None:
            try:
                view = _player(self.game["players"][0]["id"])
            except MatchError as e:
                view, failure = None, str(e)
            if view is not None:
                by_color = {pl.get("color"): pl for pl in view.get("players", [])}
                for s in seats:
                    pl = by_color.get(s["color"], {})
                    s["vp"] = (pl.get("victoryPointsBreakdown") or {}).get("total")
                    s["tr"], s["mc"] = pl.get("terraformRating"), pl.get("megacredits")
                    s["counters"] = counters(view, s["color"],
                                             self.run_dir / f"{self.game['id']}-{s['color']}.jsonl")
                if view.get("phase") != "end":
                    failure = "not ended"
        winner = None
        if failure is None:
            a = next(s for s in seats if s["side"] == "A")
            b = next(s for s in seats if s["side"] == "B")
            key = lambda s: (s["vp"] or 0, s["mc"] or 0)  # noqa: E731  VP, then MC
            winner = "A" if key(a) > key(b) else "B" if key(b) > key(a) else "tie"
        return {"deal": self.deal, "game": self.number, "game_id": self.game["id"],
                "orig_id": self.orig_id, "seats": seats, "winner": winner,
                "wall_s": round(self.elapsed(), 1), "failure": failure, "blame": blame}
