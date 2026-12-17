"""Playout worker: run a share of bot.sim.evaluate's playouts in its own process.

stdin: a header line {snap_id, mover, responses}, then one job per line,
[response index, seed]; the worker plays each as it arrives and exits at EOF.
stdout: JSON lines, {"clone": id} as each clone is made, then
{"i": index, "margin": m} (margin null when the playout gave no result, with
"error" when it raised). Each finished clone is deleted from the playout db
straight away; the caller cleans up clones of killed workers.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TFM_BASE_URL"] = "http://localhost:8081"

from bot import sim  # noqa: E402


def main():
    out = sys.stdout
    sys.stdout = sys.stderr  # keep stray prints off the result channel
    args = json.loads(sys.stdin.readline())

    def emit(msg):
        out.write(json.dumps(msg) + "\n")
        out.flush()

    for line in sys.stdin:
        i, seed = json.loads(line)
        msg = {"i": i, "seed": seed, "margin": None}
        try:
            msg["margin"] = sim.playout(args["snap_id"], args["mover"], args["responses"][i],
                                        seed, on_clone=lambda gid: emit({"clone": gid}),
                                        epsilon=args.get("epsilon", sim.EPSILON))
        except (Exception, SystemExit) as e:  # one bad playout must not end the worker
            msg["error"] = repr(e)
            print(f"playout failed: {e!r}", file=sys.stderr, flush=True)
        emit(msg)
        try:  # ~3 MB a playout: keep the RAM disk from filling
            sim.cleanup(list(sim.CLONES))
        except Exception as e:  # the margin stands; the caller can clean up later
            print(f"cleanup failed: {e!r}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
