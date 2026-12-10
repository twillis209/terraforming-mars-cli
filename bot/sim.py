"""Copy a live position into the playout server and play it out with rule players.

The main database is only ever opened read-only. Snapshots and playouts live on
the playout server (scripts/playout-server), whose database sits on a RAM disk.
`tfm._PLAYER_ID` is a module global, so parallel playouts run in separate
processes (bot/playout_worker.py); multiprocessing.Pool hung in the spike.
"""
import contextlib
import copy
import io
import json
import math
import os
import queue
import random
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterable
from pathlib import Path
from statistics import mean, stdev

import tfm
from bot.choosers import ChooserError
from bot.resolve import Unhandled, resolve
from bot.rules import RuleChooser

ROOT = Path(__file__).resolve().parent.parent
MAIN_DB = ROOT / "upstream/db/game.db"
PLAYOUT_DB = Path("/Volumes/TFMPlayout/work/db/game.db")
PLAYOUT_URL = "http://localhost:8081"
WORKER = Path(__file__).resolve().parent / "playout_worker.py"
RECENT_SAVES = 20000  # how far back game_id_of searches the saves of a cloned game
CLEANUP_TABLES = ("games", "participants", "game_results", "completed_game")
MAX_FAILS = 200  # consecutive failed submits before a playout counts as stuck
MAX_IDLE = 200   # consecutive polls with no seat to move before it counts as stuck

# Ids of every clone this process (and its workers) created; hand them to cleanup().
CLONES: set[str] = set()


class SimError(Exception):
    pass


def _read(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)


def game_id_of(player: dict, db: Path = MAIN_DB) -> str:
    """Game id for a live seat view (views carry the player id, not the game id).

    The participants table covers games created fresh; the server never writes it
    for clones, so fall back to the newest saves that mention the player and take
    the game id stored inside the save (snapshot copies keep their source's id)."""
    pid = player["id"]
    con = _read(db)
    try:
        row = con.execute("SELECT game_id FROM participants WHERE participant = ?",
                          (pid,)).fetchone()
        if row is None:
            row = con.execute(
                "SELECT json_extract(game, '$.id') FROM games "
                "WHERE rowid > (SELECT max(rowid) FROM games) - ? AND instr(game, ?) > 0 "
                "ORDER BY rowid DESC LIMIT 1", (RECENT_SAVES, f'"id":"{pid}"')).fetchone()
    finally:
        con.close()
    if row is None or row[0] is None:
        raise SimError(f"no game found for player {pid}")
    return row[0]


def _load(game_id: str, save_id: int | None, db: Path) -> tuple[int, dict]:
    """(players, serialized game) of a save; the latest save when save_id is None."""
    con = _read(db)
    try:
        if save_id is None:
            row = con.execute("SELECT players, game FROM games WHERE game_id = ? "
                              "ORDER BY save_id DESC LIMIT 1", (game_id,)).fetchone()
        else:
            row = con.execute("SELECT players, game FROM games WHERE game_id = ? AND save_id = ?",
                              (game_id, save_id)).fetchone()
    finally:
        con.close()
    if row is None:
        raise SimError(f"no save {save_id if save_id is not None else '(latest)'} of {game_id}")
    return row[0], json.loads(row[1])


def _insert(players: int, game: dict) -> tuple[str, int]:
    """Store `game` in the playout db as save 0 of a fresh id; return (id, mover seat)."""
    ids = [p["id"] for p in game["players"]]
    if game.get("activePlayer") not in ids:
        raise SimError("saved activePlayer is not a seat")
    game = copy.deepcopy(game)
    game["gameOptions"]["undoOption"] = False
    snap = "g" + uuid.uuid4().hex[:12]
    con = sqlite3.connect(PLAYOUT_DB, timeout=30)
    try:
        with con:
            con.execute("INSERT INTO games (game_id, players, save_id, game) VALUES (?, ?, 0, ?)",
                        (snap, players, json.dumps(game)))
    finally:
        con.close()
    return snap, ids.index(game["activePlayer"])


def snapshot_save(game_id: str, save_id: int, db: Path = MAIN_DB) -> tuple[str, int]:
    """Copy save `save_id` of a game into the playout db, without a currency check."""
    return _insert(*_load(game_id, save_id, db))


def snapshot(game_id: str, view: dict, db: Path = MAIN_DB) -> tuple[str, int]:
    """Copy the latest save of a game, after checking it matches the live `view`."""
    players, game = _load(game_id, None, db)
    if (game.get("generation") != view.get("generation")
            or game.get("activePlayer") != view.get("id")
            or game.get("gameAge") != view.get("gameAge")):
        raise SimError("stale snapshot")
    return _insert(players, game)


@contextlib.contextmanager
def _on_playout_server():
    """Point tfm at the playout server; restore the URL and seat afterwards."""
    saved_url, saved_pid = os.environ.get("TFM_BASE_URL"), tfm._PLAYER_ID
    os.environ["TFM_BASE_URL"] = PLAYOUT_URL
    try:
        yield
    finally:
        if saved_url is None:
            os.environ.pop("TFM_BASE_URL", None)
        else:
            os.environ["TFM_BASE_URL"] = saved_url
        tfm._PLAYER_ID = saved_pid


def _seat_order(snap_id: str) -> tuple[int, str | None]:
    """(seat count, index of the saved first player) of a snapshot."""
    con = _read(PLAYOUT_DB)
    try:
        row = con.execute("SELECT game FROM games WHERE game_id = ? AND save_id = 0",
                          (snap_id,)).fetchone()
    finally:
        con.close()
    if row is None:
        raise SimError(f"no snapshot {snap_id}")
    game = json.loads(row[0])
    ids = [p["id"] for p in game["players"]]
    return len(ids), ids.index(game["first"]) if game.get("first") in ids else 0


def clone(snap_id: str) -> tuple[str, list[str]]:
    """Clone a snapshot on the playout server: (clone id, player id per saved seat).

    The saved first player is kept (the server otherwise makes seat 0 first), and
    seats are matched by name because the server lists players in turn order."""
    seats, first = _seat_order(snap_id)
    args = ["--players", str(seats), "--set", f"clonedGamedId={snap_id}"]
    for i in range(seats):
        args += ["--player", json.dumps({"name": f"seat{i}", "first": i == first})]
    with _on_playout_server():
        for attempt in range(50):
            try:
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    game = tfm.cmd_create(args)
                break
            except SystemExit:  # 429: at most one game per millisecond
                time.sleep(0.01 * (attempt + 1))
        else:
            raise SimError(f"could not clone {snap_id}")
    CLONES.add(game["id"])
    by_name = {p["name"]: p["id"] for p in game["players"]}
    return game["id"], [by_name[f"seat{i}"] for i in range(seats)]


def _view(pid: str) -> dict:
    tfm._PLAYER_ID = pid
    return tfm.get_player()


def _play(seats: list[str], mover: int, response: dict | None, seed: int,
          max_steps: int) -> int | None:
    rng = random.Random(seed)
    choosers = {pid: RuleChooser(rng.randrange(1 << 30)) for pid in seats}
    views = {pid: _view(pid) for pid in seats}
    if response is not None:
        pid = seats[mover]
        if not tfm.has_actionable_input(views[pid]):
            return None
        tfm._PLAYER_ID = pid
        result = tfm.submit_response(copy.deepcopy(response), pre=views[pid])
        if result.status != "accepted":
            return None
        views = {p: _view(p) for p in seats}
    steps = fails = idle = 0
    while not any(v.get("phase") == "end" for v in views.values()):
        if steps >= max_steps:
            return None
        acted = False
        for pid in seats:
            v = views[pid]
            if not tfm.has_actionable_input(v):
                continue
            acted = True
            steps += 1
            tfm._PLAYER_ID = pid
            try:
                choosers[pid].observe(v)
                body, _ = resolve(v["waitingFor"], v, choosers[pid])
                result = tfm.submit_response(body, pre=v)
            except (Unhandled, ChooserError):
                result = None
            if result is not None and result.status == "accepted" and result.player:
                fails = 0
            else:
                fails += 1
                if fails > MAX_FAILS:
                    return None
        # Any move can change what every seat is waiting for: refresh them all.
        views = {p: _view(p) for p in seats}
        if acted:
            idle = 0
        else:
            idle += 1
            if idle > MAX_IDLE:
                return None
            time.sleep(0.01)
    final = _view(seats[mover])
    vp = {p["color"]: p["victoryPointsBreakdown"]["total"] for p in final["players"]}
    mine = vp.pop(final["color"])
    return mine - max(vp.values())


def playout(snap_id: str, mover: int, response: dict | None, seed: int,
            max_steps: int = 4000, on_clone=None) -> int | None:
    """Clone the snapshot, submit `response` as seat `mover` (None: no forced move),
    let rule players finish, and return the mover's VP minus the opponent's.
    None on a rejected first response, a stuck game or the step limit.
    `on_clone(id)` is called as soon as the clone exists."""
    game_id, seats = clone(snap_id)
    if on_clone:
        on_clone(game_id)
    with _on_playout_server():
        try:
            return _play(seats, mover, response, seed, max_steps)
        except SystemExit:  # tfm helpers exit on unreachable server or bad replies
            return None


def _summary(margins: list[float]) -> tuple[float, float, int]:
    n = len(margins)
    if n == 0:
        return (math.nan, math.inf, 0)
    if n == 1:
        return (float(margins[0]), math.inf, 1)
    return (mean(margins), stdev(margins) / math.sqrt(n), n)


def evaluate(snap_id: str, mover: int, responses: list[dict | None], n: int,
             workers: int = 8, time_limit: float = 120.0) -> list[tuple[float, float, int]]:
    """(mean, standard error, count) of `n` playouts per response, spread over
    `workers` subprocesses. After `time_limit` seconds the workers are killed and
    whatever has returned is used. Clone ids land in CLONES."""
    # Round-robin order, striped over workers: a cut-off leaves balanced counts.
    jobs = [(i, random.randrange(1 << 30)) for _ in range(n) for i in range(len(responses))]
    workers = max(1, min(workers, len(jobs)))
    env = {**os.environ, "TFM_BASE_URL": PLAYOUT_URL}
    lines: queue.Queue = queue.Queue()
    procs, readers = [], []
    for w in range(workers):
        p = subprocess.Popen([sys.executable, str(WORKER)], cwd=ROOT, env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
        p.stdin.write(json.dumps({"snap_id": snap_id, "mover": mover, "responses": responses,
                                  "jobs": jobs[w::workers]}))
        p.stdin.close()
        reader = threading.Thread(target=lambda f=p.stdout: [lines.put(x) for x in f],
                                  daemon=True)
        reader.start()
        procs.append(p)
        readers.append(reader)
    deadline = time.monotonic() + time_limit
    for p in procs:
        try:
            p.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()
    for reader in readers:  # pipes are closed now; let the readers drain them
        reader.join(timeout=5)
    margins: list[list[float]] = [[] for _ in responses]
    while True:
        try:
            msg = json.loads(lines.get_nowait())
        except queue.Empty:
            break
        except json.JSONDecodeError:
            continue
        if "clone" in msg:
            CLONES.add(msg["clone"])
        elif msg.get("margin") is not None:
            margins[msg["i"]].append(msg["margin"])
    return [_summary(m) for m in margins]


def cleanup(game_ids: Iterable[str]) -> None:
    """Delete these games (snapshots and clones) from the playout db."""
    ids = list(game_ids)
    if not ids:
        return
    con = sqlite3.connect(PLAYOUT_DB, timeout=30)
    try:
        with con:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                for table in CLEANUP_TABLES:
                    con.execute(f"DELETE FROM {table} WHERE game_id IN ({marks})", chunk)
    finally:
        con.close()
    CLONES.difference_update(ids)
