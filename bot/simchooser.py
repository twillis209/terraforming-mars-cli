"""Search by the in-process simulator (sim/serve.js) at the top-level action menu.

Design: docs/superpowers/specs/2026-12-17-inprocess-sim-design.md
At "Take your first/next action" the latest save of the game is sent to a
long-lived Node process, which searches on clones of the real engine and
returns a complete response body. Players named "...+buy" or "...+buyall" also
search card buying and draft picks (sim/buy.js). Follow-up prompts inside a move are answered by
the simulator's policy after replaying the move from the save. Every other prompt, and any failure, goes to
the inner (rule) chooser. Needs a local server (the save is read from its
database) and a game created with undoOption=true (so there is a save per action).
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import tfm
from bot import sim
from bot.choosers import Decision, Question
from bot.search import is_action_menu

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "sim" / "serve.js"


def node_path() -> str:
    """TFM_NODE, else the newest of the nvm nodes and the one on PATH (which may be too old)."""
    if os.environ.get("TFM_NODE"):
        return os.environ["TFM_NODE"]
    found = []
    for p in (Path.home() / ".nvm/versions/node").glob("v*/bin/node"):
        try:
            found.append((tuple(int(x) for x in p.parts[-3][1:].split(".")), str(p)))
        except ValueError:
            continue
    try:
        v = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
        found.append((tuple(int(x) for x in v[1:].split(".")), "node"))
    except (OSError, ValueError):
        pass
    return max(found)[1] if found else "node"


class SimChooser:
    """Wraps the rule chooser; `decide` handles the action menu, `choose` the rest."""

    def __init__(self, inner, player: str, seed: int | None = None):
        self.inner, self.player_spec = inner, player
        self.seed = seed if seed is not None else int(time.time()) % 1_000_000
        self.calls = 0
        self.proc = None
        self.game_id = None
        self.last_search: dict = {}
        self.spent = 0.0
        self.trail = None  # (save, own answers since it), to reach follow-up prompts

    def __getattr__(self, name):
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    def observe(self, player):
        if hasattr(self.inner, "observe"):
            self.inner.observe(player)

    def choose(self, q: Question) -> Decision:
        return self.inner.choose(q)

    def _ask(self, request: dict) -> dict:
        if self.proc is None or self.proc.poll() is not None:
            self.proc = subprocess.Popen([node_path(), str(SERVE)], cwd=ROOT, text=True,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL)
        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise sim.SimError(f"sim/serve.js exited (code {self.proc.poll()})")
        return json.loads(line)

    def _buy_offer(self, player) -> list | None:
        """Card names on offer when this player searches the pending buy or draft prompt, else None."""
        wf = player.get("waitingFor") or {}
        suffix = re.search(r"\+(buy|buyall)(:\d+(~\d+)?)?$", self.player_spec)
        if not suffix or player.get("phase") not in ("research", "drafting"):
            return None
        if player["phase"] == "drafting":
            keep = wf.get("type") == "card" and tfm.title_of(wf).startswith("Select a card to keep")
            return [c["name"] for c in wf["cards"]] if keep else None
        if wf.get("type") == "initialCards" and suffix[1] == "buyall":
            groups = wf["options"]
        elif wf.get("type") == "card" and "to buy" in tfm.title_of(wf):
            groups = [wf]
        else:
            return None
        return [c["name"] for g in groups for c in g.get("cards", [])]

    def _follow_up(self, player):
        """Answer a prompt that is not a menu or a searched buy: replay from the save of the
        last answer, else from the latest save. None (the inner chooser) if neither gets there."""
        wf, t0 = player["waitingFor"], time.monotonic()
        log = self.last_search = {"backend": "sim", "player": self.player_spec, "followup": True,
                                  "seconds": 0.0, "error": None}
        try:
            if self.game_id is None:
                self.game_id = sim.game_id_of(player)
            tries = [self.trail] if self.trail else []
            tries.append((sim._load(self.game_id, None, sim.MAIN_DB)[1], []))
            for save, replay in tries:
                self.calls += 1
                reply = self._ask({"id": self.calls, "save": save, "color": player.get("color"),
                                   "player": self.player_spec, "seed": self.seed * 7919 + self.calls,
                                   "prompt": wf, "replay": replay})
                if not reply.get("error"):
                    break
            else:
                raise sim.SimError(reply["error"])
        except (sim.SimError, OSError, ValueError) as e:
            self.trail = None
            log.update(error=f"{type(e).__name__}: {e}", seconds=round(time.monotonic() - t0, 2))
            return None
        self.trail = (save, [*replay, reply["body"]])
        log["seconds"] = round(time.monotonic() - t0, 2)
        title = tfm.title_of(wf)
        q = Question("followup", title, [json.dumps(reply["body"])], 1, 1, "cheap")
        return reply["body"], [(q, Decision([0], reason=f"sim {self.player_spec}", model="sim"), (title, "followup"))]

    def _bought(self, wf, reply, stats, log, t0):
        """The decision for a searched buy, logged with the prompt's own question kind."""
        labels = [s["label"] for s in stats]
        picks = [i for i, s in enumerate(stats) if s.get("bought")]
        log.update(candidates=labels, means=[s["mean"] for s in stats], counts=[s["n"] for s in stats],
                   pick=[labels[i] for i in picks], searched=True, playouts=reply.get("playouts"),
                   failed=reply.get("failed"), seconds=round(time.monotonic() - t0, 2))
        title = tfm.title_of(wf)
        q = Question("buy", title, labels, 0, len(labels), "strong")
        d = Decision(picks, reason=f"sim {self.player_spec}", model="sim")
        return reply["body"], [(q, d, (title, "search"))]

    def decide(self, player, context="", aids=frozenset()):
        """(response, decisions) for the action menu, or None to defer to the inner
        chooser. Fills last_search whenever the search was attempted."""
        self.last_search = {}
        wf = player.get("waitingFor")
        offer = None if is_action_menu(wf) else self._buy_offer(player)
        if offer is None and not is_action_menu(wf):
            return self._follow_up(player) if wf else None
        t0 = time.monotonic()
        log = self.last_search = {"backend": "sim", "player": self.player_spec, "candidates": [],
                                  "means": [], "ses": [], "counts": [], "pick": None,
                                  "overrode": False, "seconds": 0.0, "error": None}
        try:
            if self.game_id is None:
                self.game_id = sim.game_id_of(player)
            _, game = sim._load(self.game_id, None, sim.MAIN_DB)
            if game.get("generation") != player.get("generation") or (
                    game.get("phase") != player.get("phase") if offer is not None else
                    game.get("activePlayer") != player.get("id")
                    or game.get("gameAge") != player.get("gameAge")):
                raise sim.SimError("stale save")
            self.calls += 1
            reply = self._ask({"id": self.calls, "save": game, "color": player.get("color"),
                               "player": self.player_spec, "seed": self.seed * 7919 + self.calls,
                               "offer": offer})
            if reply.get("error"):
                raise sim.SimError(reply["error"])
            self.trail = (game, [reply["body"]])
        except (sim.SimError, OSError, ValueError) as e:
            self.trail = None
            log["error"] = f"{type(e).__name__}: {e}"
            log["seconds"] = round(time.monotonic() - t0, 2)
            return None
        stats = reply.get("stats") or []
        if offer is not None:
            return self._bought(wf, reply, stats, log, t0)
        pick = reply.get("pick", 0)
        log.update(candidates=[s["label"] for s in stats], means=[s["mean"] for s in stats],
                   ses=[s.get("se") for s in stats], counts=[s["n"] for s in stats],
                   pick=stats[pick]["label"] if stats else None, overrode=bool(stats) and pick != 0,
                   searched=reply.get("searched"), seconds=round(time.monotonic() - t0, 2))
        labels = [s["label"] for s in stats] or ["(rule pick)"]
        title = tfm.title_of(wf)
        q = Question("rank", title, labels, 1, len(labels), "strong")
        d = Decision([pick if stats else 0], reason=f"sim {self.player_spec}", model="sim")
        return reply["body"], [(q, d, (title, "search"))]
