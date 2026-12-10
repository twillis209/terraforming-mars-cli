"""Playout worker: run a share of bot.sim.evaluate's playouts in its own process.

stdin: one JSON object {snap_id, mover, responses, jobs: [[response index, seed], ...]}.
stdout: JSON lines, {"clone": id} as each clone is made, then {"i": index, "margin": m}
(margin null when the playout gave no result). Each finished clone is deleted from the
playout db straight away; the caller cleans up clones of killed workers.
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
    args = json.load(sys.stdin)

    def emit(msg):
        out.write(json.dumps(msg) + "\n")
        out.flush()

    for i, seed in args["jobs"]:
        try:
            margin = sim.playout(args["snap_id"], args["mover"], args["responses"][i], seed,
                                 on_clone=lambda gid: emit({"clone": gid}))
            sim.cleanup(list(sim.CLONES))  # ~3 MB a playout: keep the RAM disk from filling
        except (Exception, SystemExit) as e:  # one bad playout must not end the worker
            print(f"playout failed: {e!r}", file=sys.stderr)
            margin = None
        emit({"i": i, "margin": margin})


if __name__ == "__main__":
    main()
