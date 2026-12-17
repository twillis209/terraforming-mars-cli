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
import tempfile
import threading
import time
import urllib.error
import urllib.request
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
EPSILON = 0.15   # rule players' chance of a random top-level action (RuleChooser)

# Ids of every clone this process (and its workers) created; hand them to cleanup().
CLONES: set[str] = set()
# Diagnostics of the last evaluate(): attempted, failed, errors, stderr log path.
LAST_EVAL: dict = {}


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
          max_steps: int, epsilon: float = EPSILON) -> int | None:
    rng = random.Random(seed)
    choosers = {pid: RuleChooser(rng.randrange(1 << 30), epsilon) for pid in seats}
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
            max_steps: int = 4000, on_clone=None, epsilon: float = EPSILON) -> int | None:
    """Clone the snapshot, submit `response` as seat `mover` (None: no forced move),
    let rule players finish, and return the mover's VP minus the opponent's.
    None on a rejected first response, a stuck game or the step limit.
    `on_clone(id)` is called as soon as the clone exists. `epsilon`: the rule
    players' chance of a random top-level action."""
    game_id, seats = clone(snap_id)
    if on_clone:
        on_clone(game_id)
    with _on_playout_server():
        try:
            return _play(seats, mover, response, seed, max_steps, epsilon)
        except SystemExit:  # tfm helpers exit on unreachable server or bad replies
            return None


def _summary(margins: list[float]) -> tuple[float, float, int]:
    n = len(margins)
    if n == 0:
        return (math.nan, math.inf, 0)
    if n == 1:
        return (float(margins[0]), math.inf, 1)
    return (mean(margins), stdev(margins) / math.sqrt(n), n)


def _server_up() -> bool:
    try:
        with urllib.request.urlopen(PLAYOUT_URL + "/", timeout=5) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def evaluate(snap_id: str, mover: int, responses: list[dict | None], n: int,
             workers: int = 8, time_limit: float = 120.0,
             epsilon: float = EPSILON) -> list[tuple[float, float, int]]:
    """(mean, standard error, count) of `n` playouts per response, spread over
    `workers` subprocesses. After `time_limit` seconds the workers are killed and
    whatever has returned is used. Clone ids land in CLONES; attempted and failed
    counts, errors and the workers' stderr log land in LAST_EVAL.

    Workers pull jobs one at a time from a single round-robin list (response
    inner), so a cut-off, a slow worker or a crashed one costs every response
    about equally. Common random numbers: replicate k of every response uses the
    same seed, so the rule players make the same random choices (the clone keeps
    the save's server rng) until the lines diverge, and response differences
    carry less independent noise.
    Raises SimError if the playout server is down, no worker
    returns anything, or every playout failed with an error."""
    if not _server_up():
        raise SimError(f"playout server not reachable at {PLAYOUT_URL}")
    seeds = [random.randrange(1 << 30) for _ in range(n)]
    jobs = [(i, seed) for seed in seeds for i in range(len(responses))]
    attempted = [0] * len(responses)
    failed = [0] * len(responses)
    errors: list[str] = []
    margins: list[list[float]] = [[] for _ in responses]
    by_seed: list[dict[int, float]] = [{} for _ in responses]  # for paired comparisons
    log = tempfile.NamedTemporaryFile("w+", prefix="tfm-playout-", suffix=".log", delete=False)
    LAST_EVAL.clear()
    LAST_EVAL.update(attempted=attempted, failed=failed, errors=errors, stderr=log.name,
                     by_seed=by_seed)
    if not jobs:
        return []
    env = {**os.environ, "TFM_BASE_URL": PLAYOUT_URL}
    events: queue.Queue = queue.Queue()  # (worker, line), line None at EOF
    procs, in_flight = [], {}
    header = json.dumps({"snap_id": snap_id, "mover": mover, "responses": responses,
                         "epsilon": epsilon})

    def send(w: int) -> None:
        """Give worker w the next job, or close its stdin when none are left."""
        p = procs[w]
        try:
            if jobs:
                job = jobs.pop(0)
                p.stdin.write(json.dumps(job) + "\n")
                p.stdin.flush()
                in_flight[w] = job
            else:
                p.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            if w in in_flight:
                jobs.insert(0, in_flight.pop(w))  # hand it to another worker

    for w in range(max(1, min(workers, len(jobs)))):
        p = subprocess.Popen([sys.executable, str(WORKER)], cwd=ROOT, env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        procs.append(p)
        threading.Thread(target=lambda f=p.stdout, w=w: ([events.put((w, x)) for x in f],
                                                         events.put((w, None))),
                         daemon=True).start()
        try:
            p.stdin.write(header + "\n")
        except (BrokenPipeError, OSError):
            pass
        send(w)
    deadline = time.monotonic() + time_limit
    live, results = len(procs), 0
    while live:
        try:
            w, line = events.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            break  # time limit
        if line is None:  # worker exited; its in-flight playout is lost
            live -= 1
            job = in_flight.pop(w, None)
            if job is not None:
                attempted[job[0]] += 1
                failed[job[0]] += 1
                errors.append(f"worker {w} exited mid-playout")
            continue  # the others keep pulling
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "clone" in msg:
            CLONES.add(msg["clone"])
            continue
        results += 1
        i = msg["i"]
        in_flight.pop(w, None)
        attempted[i] += 1
        if msg.get("margin") is None:
            failed[i] += 1
            if msg.get("error"):
                errors.append(msg["error"])
        else:
            margins[i].append(msg["margin"])
            if msg.get("seed") is not None:
                by_seed[i][msg["seed"]] = msg["margin"]
        send(w)
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()
    while True:  # clone ids from workers killed at the time limit
        try:
            _, line = events.get(timeout=0.2)
        except queue.Empty:
            break
        if line and '"clone"' in line:
            with contextlib.suppress(json.JSONDecodeError):
                CLONES.add(json.loads(line)["clone"])
    log.close()
    LAST_EVAL["returncodes"] = [p.returncode for p in procs]
    if results == 0:
        raise SimError(f"no playout results; worker stderr: {_tail(log.name)}")
    if errors and not any(margins):
        raise SimError(f"every playout failed: {errors[0]}; worker stderr: {log.name}")
    if not errors and not Path(log.name).stat().st_size:
        os.unlink(log.name)  # nothing to keep
        LAST_EVAL["stderr"] = None
    return [_summary(m) for m in margins]


def _tail(path: str, lines: int = 5) -> str:
    try:
        return " | ".join(Path(path).read_text().strip().splitlines()[-lines:]) or "(empty)"
    except OSError:
        return "(unreadable)"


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
