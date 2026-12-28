#!/usr/bin/env python3
"""Fit the learned playout policy to recorded search decisions.

    python3 sim/fit_policy.py DECISIONS.jsonl [...] --out sim/policy-weights.json

Each input line is one search decision from `sim/arena.js --record`: the features of
every candidate, each candidate's mean playout margin and the search's pick. The model
is linear scores with a softmax over a decision's candidates. The target is a soft
distribution over candidates, softmax(mean / TAU), so near-ties count as ties and
clear wins count fully. Games are split into train and held-out by decision order.
With --start FILE the fit begins at that file's weights and the penalty pulls towards them,
so features the new games rarely show keep what they had.
"""
import argparse
import json
import math

import numpy as np


def load(paths):
    """Decisions as {pick, means, f}, f holding each candidate's (feature ids, values), and {feature: id}.
    Arrays, not dictionaries: 100,000 decisions would otherwise need some 20 GB."""
    rows, ids = [], {}
    for p in paths:
        with open(p) as fh:
            for line in fh:
                d = json.loads(line)
                if len(d["cands"]) < 2 or any(c["mean"] is None for c in d["cands"]):
                    continue
                f = [(np.array([ids.setdefault(k, len(ids)) for k in c["f"]], dtype=np.int32),
                      np.array(list(c["f"].values()), dtype=float)) for c in d["cands"]]
                rows.append({"pick": d["pick"], "means": [c["mean"] for c in d["cands"]], "f": f})
    return rows, ids


class Sparse:
    """Rows of features as (row, column, value) triplets, with the two products the fit needs."""

    def __init__(self, r, c, v, shape):
        self.r, self.c, self.v, self.shape = r, c, v, shape

    def __matmul__(self, w):
        return np.bincount(self.r, self.v * w[self.c], self.shape[0])

    def t(self, y):
        return np.bincount(self.c, self.v * y[self.r], self.shape[1])

    def scale(self):
        top = np.zeros(self.shape[1])
        np.maximum.at(top, self.c, np.abs(self.v))
        return np.maximum(top, 1e-9)


def build(rows, ids, index, tau):
    """Sparse X (candidates x features), group id per candidate, soft target, hard pick."""
    column = np.full(len(ids), -1, dtype=np.int32)
    for k, i in ids.items():
        column[i] = index.get(k, -1)
    cs, vs, counts, groups, target, hard = [], [], [], [], [], []
    for g, d in enumerate(rows):
        means = np.array(d["means"], dtype=float)
        t = np.exp((means - means.max()) / tau)
        t /= t.sum()
        for j, (k, v) in enumerate(d["f"]):
            c = column[k]
            keep = (v != 0) & (c >= 0)
            c, v = c[keep], v[keep]
            if j == 0 and "rule" in index:  # candidate 0 is the rule player's own pick
                c, v = np.append(c, index["rule"]), np.append(v, 1.0)
            cs.append(c)
            vs.append(v)
            counts.append(len(c))
            groups.append(g)
            target.append(t[j])
            hard.append(1.0 if j == d["pick"] else 0.0)
    r = np.repeat(np.arange(len(counts), dtype=np.int32), counts)
    return (Sparse(r, np.concatenate(cs), np.concatenate(vs), (len(groups), len(index))),
            np.array(groups), np.array(target), np.array(hard))


def probs(X, groups, w, n):
    s = X @ w
    top = np.full(n, -np.inf)
    np.maximum.at(top, groups, s)
    e = np.exp(s - top[groups])
    z = np.zeros(n)
    np.add.at(z, groups, e)
    return e / z[groups]


def agreement(X, groups, w, hard, n):
    """Share of decisions where the top-scored candidate is the search's pick."""
    s = X @ w
    best = np.full(n, -np.inf)
    np.maximum.at(best, groups, s)
    is_top = s >= best[groups] - 1e-12
    hit = np.zeros(n)
    np.maximum.at(hit, groups, is_top * hard)
    return hit.mean()


def regret(X, groups, w, rows):
    """Mean playout margin given up by the model's top choice, against the search's best."""
    s = X @ w
    out, at = [], 0
    for d in rows:
        means = d["means"]
        k = len(means)
        out.append(max(means) - means[int(np.argmax(s[at:at + k]))])
        at += k
    return float(np.mean(out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--out", default="sim/policy-weights.json")
    ap.add_argument("--tau", type=float, default=4.0, help="VP scale of the soft target")
    ap.add_argument("--l2", type=float, default=1e-4)
    ap.add_argument("--steps", type=int, default=3000)
    ap.add_argument("--lr", type=float, default=0.5)
    ap.add_argument("--holdout", type=float, default=0.15)
    ap.add_argument("--start", help="weights file to start from and shrink towards")
    ap.add_argument("--no-rule", action="store_true", help="leave out the rule-player's-pick feature")
    args = ap.parse_args()

    rows, ids = load(args.inputs)
    cut = int(len(rows) * (1 - args.holdout))
    train, held = rows[:cut], rows[cut:]
    seen = np.zeros(len(ids), dtype=bool)
    for d in train:
        for k, _ in d["f"]:
            seen[k] = True
    names = [k for k, i in ids.items() if seen[i]]
    start = {}
    if args.start:
        with open(args.start) as fh:
            start = json.load(fh)["weights"]
    names = sorted(names)
    if not args.no_rule:
        names.append("rule")
    index = {k: i for i, k in enumerate(names)}
    X, G, T, H = build(train, ids, index, args.tau)
    Xh, Gh, Th, Hh = build(held, ids, index, args.tau)
    scale = X.scale()
    X.v, Xh.v = X.v / scale[X.c], Xh.v / scale[Xh.c]

    prior = np.array([start.get(k, 0.0) for k in names]) * scale
    w = prior.copy()
    m = np.zeros_like(w)
    v = np.zeros_like(w)
    for step in range(1, args.steps + 1):          # Adam on the cross-entropy to the soft target
        p = probs(X, G, w, len(train))
        grad = X.t(p - T) / len(train) + args.l2 * (w - prior)
        m = 0.9 * m + 0.1 * grad
        v = 0.999 * v + 0.001 * grad * grad
        w -= args.lr * 0.02 * (m / (1 - 0.9 ** step)) / (np.sqrt(v / (1 - 0.999 ** step)) + 1e-8)

    def report(name, X_, G_, H_, rows_):
        first = np.mean([1.0 if d["pick"] == 0 else 0.0 for d in rows_])
        own = np.mean([max(d["means"]) - d["means"][0] for d in rows_])
        rand = np.mean([max(d["means"]) - np.mean(d["means"])
                        for d in rows_])
        print(f"{name}: {len(rows_)} decisions | agreement with search {agreement(X_, G_, w, H_, len(rows_)):.1%} "
              f"(rule player {first:.1%}) | margin given up {regret(X_, G_, w, rows_):.2f} VP "
              f"(rule player {own:.2f}, random {rand:.2f})")

    report("train", X, G, H, train)
    report("held-out", Xh, Gh, Hh, held)
    weights = {**start, **{k: float(w[i] / scale[i]) for k, i in index.items()}}
    out = {"tau": args.tau, "decisions": len(train), "weights": weights}
    try:  # the award rule and tile weights are not fitted here: keep them across refits
        with open(args.out) as fh:
            old = json.load(fh)
        out = {**old, **out}
    except FileNotFoundError:
        pass
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    top = sorted(weights.items(), key=lambda kv: -abs(kv[1] * scale[index[kv[0]]]) if kv[0] in index else 0)[:12]
    print("largest effects:", ", ".join(f"{k} {v * scale[index[k]]:+.2f}" for k, v in top))
    print(f"wrote {args.out} ({len(weights)} weights)")


if __name__ == "__main__":
    main()
