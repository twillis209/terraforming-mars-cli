#!/usr/bin/env python3
"""Fit the evaluator (sim/value.js) to self-play positions.

    python3 sim/fit_value.py POSITIONS.jsonl [...] --out sim/value-expansions.json [--drop hand,open,...]

Each file is the output of `node sim/value.js`: a header with the inputs' names and a hash of the
player weights, then one line per position and side: the inputs x and the final margin y. The model
is a network with two hidden layers of tanh units, fitted by Adam to squared error. One game in ten
is held out to report the error.
"""
import argparse
import json

import numpy as np

SCALE = 20.0


def load(paths):
    names, fitted, xs, ys, games = None, None, [], [], []
    for p in paths:
        with open(p) as fh:
            head = json.loads(next(fh))
            if names is not None and (head["names"] != names or head["fitted"] != fitted):
                raise SystemExit(f"{p} has other inputs or other player weights than the first file")
            names, fitted = head["names"], head["fitted"]
            for line in fh:
                d = json.loads(line)
                xs.append(np.array(d["x"], dtype=np.float32))
                ys.append(d["y"])
                games.append(d["game"])
    return names, fitted, np.array(xs, dtype=float), np.array(ys, dtype=float), np.array(games)


def forward(params, x):
    a = np.tanh(x @ params[0] + params[1])
    b = np.tanh(a @ params[2] + params[3])
    return a, b, b @ params[4] + params[5]


def fit(x, y, hidden, epochs, seed, decay):
    rng = np.random.default_rng(seed)
    n = x.shape[1]
    params = [rng.normal(0, 1 / np.sqrt(n), (n, hidden)), np.zeros(hidden),
              rng.normal(0, 1 / np.sqrt(hidden), (hidden, hidden)), np.zeros(hidden),
              rng.normal(0, 0.1, (hidden, 1)), np.zeros(1)]
    m, v, t = [p * 0 for p in params], [p * 0 for p in params], 0
    target = y[:, None] / SCALE
    for ep in range(epochs):
        lr = 2e-3 * (1 - ep / epochs) + 1e-5
        for i in np.array_split(rng.permutation(len(x)), max(1, len(x) // 256)):
            a, b, o = forward(params, x[i])
            d = (o - target[i]) / len(i)
            db = d @ params[4].T * (1 - b * b)
            da = db @ params[2].T * (1 - a * a)
            grads = [x[i].T @ da, da.sum(0), a.T @ db, db.sum(0), b.T @ d, d.sum(0)]
            t += 1
            for j, g in enumerate(grads):
                g = g + decay * params[j]
                m[j] = 0.9 * m[j] + 0.1 * g
                v[j] = 0.999 * v[j] + 0.001 * g * g
                params[j] = params[j] - lr * (m[j] / (1 - 0.9 ** t)) / (np.sqrt(v[j] / (1 - 0.999 ** t)) + 1e-8)
    return params


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--drop", default="", help="leave out inputs whose name starts with any of these, comma-separated")
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--decay", type=float, default=1e-3, help="pull of the weights towards zero")
    args = ap.parse_args()
    names, fitted, x, y, games = load(args.files)
    drop = tuple(d for d in args.drop.split(",") if d)
    keep = [i for i, n in enumerate(names) if not (drop and n.startswith(drop))]
    x = x[:, keep]
    mean, sd = x.mean(0), x.std(0) + 1e-6
    x = (x - mean) / sd
    test = games % 10 == 0
    params = fit(x[~test], y[~test], args.hidden, args.epochs, 0, args.decay)
    left = x[:, keep.index(names.index("left"))] * sd[keep.index(names.index("left"))] + mean[keep.index(names.index("left"))]
    miss = (SCALE * forward(params, x)[2][:, 0] - y) ** 2
    print(f"{len(x)} positions, {len(keep)} inputs; held-out error {miss[test].mean() ** 0.5:.2f} VP (margins vary by {y[test].std():.2f})")
    for a, b in [(0, 10), (10, 20), (20, 30), (30, 43)]:
        k = test & (left >= a) & (left < b)
        if k.any():
            print(f"  {a}-{b} steps left: {miss[k].mean() ** 0.5:.2f}")
    layers = [{"w": params[i].tolist(), "b": params[i + 1].tolist()} for i in (0, 2, 4)]
    with open(args.out, "w") as fh:
        json.dump({"fitted": fitted, "names": [names[i] for i in keep], "mean": mean.tolist(), "sd": sd.tolist(),
                   "scale": SCALE, "layers": layers}, fh)


if __name__ == "__main__":
    main()
