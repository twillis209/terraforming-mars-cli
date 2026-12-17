"""Playout search at the top-level action menu: the model proposes, simulation decides.

Design: docs/superpowers/specs/2026-12-09-playout-search-design.md
At "Take your first/next action" (from --search-from-gen on), the model ranks up
to K candidate actions; each is built into a complete server response, played
out N times on the playout server (bot/sim.py), and the model's first choice is
replaced only when another candidate beats it by two standard errors of the
difference and by at least min_gap VP (default 3). Any search failure falls
back to the model's first choice.
"""
import math
import time

import tfm
from bot import sim
from bot.choosers import ChooserError, Decision, Question
from bot.resolve import Unhandled, _viable, card_detail, card_label, option_label, resolve

MENU_TITLES = ("Take your first action", "Take your next action")
EXCLUDED = ("Sell patents", "Undo")

# (label, index into waiting_for["options"], card or standard project name or None)
Candidate = tuple[str, int, str | None]


def is_action_menu(waiting_for: dict | None) -> bool:
    return bool(waiting_for) and waiting_for.get("type") == "or" \
        and tfm.title_of(waiting_for).startswith(MENU_TITLES)


def _expand(waiting_for: dict) -> list[tuple[Candidate, str]]:
    """Candidates with their detail text (card rules) for the ranking question."""
    out = []
    for i, opt in enumerate(waiting_for.get("options") or []):
        title = tfm.title_of(opt)
        if title.strip().startswith(EXCLUDED) or not _viable(opt):
            continue
        if opt.get("type") == "projectCard":  # Play project card, Standard projects
            for c in opt.get("cards") or []:
                if not c.get("isDisabled"):
                    out.append(((f"{title}: {card_label(c)}", i, c["name"]), card_detail(c)))
        else:
            out.append(((option_label(opt), i, None), ""))
    return out


def candidates(waiting_for: dict) -> list[Candidate]:
    """One candidate per enabled card under "Play project card" and per enabled
    standard project; one per other top-level option. No Sell patents, no Undo."""
    return [c for c, _ in _expand(waiting_for)]


def _card_matches(label: str, name: str) -> bool:
    return label == name or label.startswith((name + " (", name + " ["))


class _Forcing:
    """Answers the menu with the candidate's option and the card/project question
    with its name; every other question goes to `inner`."""

    def __init__(self, inner, waiting_for: dict, cand: Candidate):
        self.inner = inner
        self.top_title = tfm.title_of(waiting_for)
        opt = waiting_for["options"][cand[1]]
        self.top_label = option_label(opt)
        self.sub_title = tfm.title_of(opt)
        self.sub = cand[2]

    def __getattr__(self, name):  # raw_response and friends
        return getattr(self.inner, name)

    def choose(self, q: Question) -> Decision:
        if q.kind == "or" and q.title == self.top_title:
            if self.top_label not in q.labels:
                raise ChooserError(f"forced option {self.top_label!r} not offered")
            return Decision([q.labels.index(self.top_label)], reason="search candidate",
                            model="search")
        if self.sub is not None and q.kind == "projectCard" and q.title == self.sub_title:
            hits = [i for i, label in enumerate(q.labels) if _card_matches(label, self.sub)]
            if not hits:
                raise ChooserError(f"forced card {self.sub!r} not offered (unaffordable?)")
            return Decision([hits[0]], reason="search candidate", model="search")
        return self.inner.choose(q)


def forced_response(waiting_for, player, inner, cand: Candidate, context="", aids=frozenset()):
    """(response, decisions) that take candidate `cand`; raises ChooserError,
    Unhandled or ValueError when it can't be built as intended."""
    response, decisions = resolve(waiting_for, player, _Forcing(inner, waiting_for, cand),
                                  context, aids)
    if response.get("index") != cand[1]:
        raise ValueError(f"built option {response.get('index')}, wanted {cand[1]}")
    if cand[2] is not None and (response.get("response") or {}).get("card") != cand[2]:
        raise ValueError(f"built card {(response.get('response') or {}).get('card')!r}, "
                         f"wanted {cand[2]!r}")
    return response, decisions


def _num(x):
    return None if x is None or not math.isfinite(x) else round(x, 3)


MIN_GAP = 3.0  # VP; near-deterministic playouts make tiny gaps pass the SE test


def override(results: list[tuple[float, float, int]], min_gap: float = MIN_GAP) -> int:
    """Index to submit: 0 (the model's first choice) unless another candidate's mean
    beats it by at least max(2 * sqrt(se_first^2 + se_other^2), min_gap); then the
    best such. Under common random numbers the SE term ignores the positive
    correlation between candidates, so it overstates the difference's SE."""
    m0, s0, c0 = results[0]
    if not c0 or math.isnan(m0):
        return 0
    best = 0
    for j, (m, s, c) in enumerate(results[1:], 1):
        if not c or math.isnan(m):
            continue
        gap = m - m0
        if gap > 0 and gap >= max(2 * math.sqrt(s0 ** 2 + s ** 2), min_gap) \
                and m > results[best][0]:
            best = j
    return best


def best(results: list[tuple[float, float, int]]) -> int:
    """Index of the highest mean among candidates with a finished playout; ties go
    to the earlier candidate. 0 when none finished."""
    pick, top = 0, -math.inf
    for j, (m, _, c) in enumerate(results):
        if c and not math.isnan(m) and m > top:
            pick, top = j, m
    return pick


def _own_candidate(response: dict, cands: list[Candidate]) -> Candidate | None:
    """The candidate a normally resolved menu response corresponds to."""
    index = response.get("index")
    card = (response.get("response") or {}).get("card")
    for c in cands:
        if c[1] == index and c[2] in (None, card):
            return c
    return None


class SearchChooser:
    """Wraps a chooser; `decide` handles the action menu, `choose` the rest.

    propose "rank": the inner chooser (a model) ranks up to k candidates.
    propose "all": the inner chooser's own menu answer goes first, then every
    other candidate in menu order (at most max_candidates in all; 0 = no cap).
    select "override": the first candidate stands unless `override` says otherwise.
    select "best": the highest playout mean wins (`best`)."""

    def __init__(self, inner, playouts: int, from_gen: int, k: int = 3,
                 min_gap: float = MIN_GAP, propose: str = "rank",
                 select: str = "override", max_candidates: int = 0,
                 epsilon: float = sim.EPSILON):
        self.inner, self.playouts, self.from_gen, self.k = inner, playouts, from_gen, k
        self.min_gap = min_gap
        self.propose, self.select, self.max_candidates = propose, select, max_candidates
        self.epsilon = epsilon
        self.player: dict = {}
        self.last_search: dict = {}

    # -- plain chooser passthrough -----------------------------------------
    def __getattr__(self, name):  # raw_response, models, ...
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    @property
    def spent(self):
        return getattr(self.inner, "spent", 0.0)

    def observe(self, player):
        self.player = player
        if hasattr(self.inner, "observe"):
            self.inner.observe(player)

    def choose(self, q: Question) -> Decision:
        return self.inner.choose(q)

    # -- search ------------------------------------------------------------
    def decide(self, player, context="", aids=frozenset()):
        """(response, decisions) for the action menu, or None to defer to the normal
        resolve path. Fills last_search whenever the search ran (even on failure)."""
        self.last_search = {}
        wf = player.get("waitingFor")
        if not is_action_menu(wf) or (player.get("generation") or 0) < self.from_gen:
            return None
        expanded = _expand(wf)
        if len(expanded) < 2:
            return None
        t0 = time.monotonic()
        spent0 = self.spent
        cands = [c for c, _ in expanded]
        log = self.last_search = {"candidates": [c[0] for c in cands], "ranked": [], "order": [],
                                  "means": [], "ses": [], "counts": [], "failed": [],
                                  "pick": None, "overrode": False, "playouts": self.playouts,
                                  "min_gap": self.min_gap, "propose": self.propose,
                                  "select": self.select, "epsilon": self.epsilon,
                                  "seconds": 0.0, "error": None}
        q = Question("rank", tfm.title_of(wf), [c[0] for c in cands], 1, min(self.k, len(cands)),
                     "strong", context, [d for _, d in expanded])
        built = []  # (candidate, response, decisions)
        if self.propose == "all":
            try:
                own_response, own_decisions = resolve(wf, player, self.inner, context, aids)
            except (ChooserError, Unhandled) as e:
                log["error"] = f"own pick: {e}"
                log["seconds"] = round(time.monotonic() - t0, 1)
                return None
            own = _own_candidate(own_response, cands)
            if own is None:  # e.g. Sell patents: not a candidate, so nothing to compare
                log["error"] = "own pick is not a candidate"
                log["seconds"] = round(time.monotonic() - t0, 1)
                return None
            built.append((own, own_response, own_decisions))
            order = [c for c in cands if c != own]
            if self.max_candidates:
                order = order[:max(0, self.max_candidates - 1)]
            rank = Decision([cands.index(own)], reason="own pick", model="search")
        else:
            try:
                rank = self.inner.choose(q)
            except ChooserError as e:
                log["error"] = f"rank: {e}"
                log["seconds"] = round(time.monotonic() - t0, 1)
                return None
            order = [cands[i] for i in rank.indices]
        log["ranked"] = [c[0] for c, _, _ in built] + [c[0] for c in order]
        log["reason"] = rank.reason

        skipped = []
        for cand in order:
            try:
                built.append((cand, *forced_response(wf, player, self.inner, cand, context, aids)))
            except (ChooserError, Unhandled, ValueError) as e:
                skipped.append(f"{cand[0]}: {e}")
            # The model's first choice must be buildable; rank-only builds no others.
            if not built or self.playouts <= 0:
                break
        if skipped:
            log["skipped"] = skipped
        if not built:
            log["error"] = "first choice not buildable: " + "; ".join(skipped)
            log["seconds"] = round(time.monotonic() - t0, 1)
            return None
        log["order"] = [c[0] for c, _, _ in built]

        pick = 0
        if self.playouts > 0 and len(built) >= 2:
            snap = None
            try:
                snap, mover = sim.snapshot(sim.game_id_of(player), player)
                results = sim.evaluate(snap, mover, [r for _, r, _ in built], self.playouts,
                                       epsilon=self.epsilon)
                log["means"] = [_num(m) for m, _, _ in results]
                log["ses"] = [_num(s) for _, s, _ in results]
                log["counts"] = [c for _, _, c in results]
                log["failed"] = list(sim.LAST_EVAL.get("failed") or [])
                pick = best(results) if self.select == "best" \
                    else override(results, self.min_gap)
            except Exception as e:  # any sim failure: keep the model's first choice
                log["error"] = f"{type(e).__name__}: {e}"
            finally:
                try:
                    sim.cleanup(({snap} if snap else set()) | sim.CLONES)
                except Exception as e:
                    log["cleanup_error"] = f"{type(e).__name__}: {e}"
        cand, response, decisions = built[pick]
        log["pick"] = cand[0]
        log["overrode"] = pick != 0
        log["seconds"] = round(time.monotonic() - t0, 1)

        # The rank row carries all of this search's model spend except the picked
        # candidate's own decisions (e.g. other candidates' award or space choices).
        own = sum(d.cost for _, d, _ in decisions)
        rank.cost = max(0.0, self.spent - spent0 - own)
        if pick:
            rank.reason = (f"search override: {cand[0]} over {built[0][0][0]} "
                           f"(model: {rank.reason})")
        rank_row = (q, Decision([cands.index(c) for c in (b[0] for b in built)],
                                rank.reason, rank.model, rank.input_tokens,
                                rank.output_tokens, rank.cache_read_tokens, rank.cost),
                    (tfm.title_of(wf), "search"))
        return response, [rank_row, *decisions]
