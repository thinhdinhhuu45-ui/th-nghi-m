#!/usr/bin/env python3
"""Compare two native implementations on identical recorded observations.

The reference binary drives the locked simulator and records protocol events.
The candidate binary is replayed on those events, so a difference is an agent
decision difference rather than a difference in simulator feedback.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
BENCH = WORK / "recovered_bench" / "fishbot"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BENCH))
from bench import hash_lock  # noqa: E402
from evaluate_agent import NativeAgent, grid_spec, json_safe  # noqa: E402
from parity import record_reference, replay_native  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference-binary", required=True, type=Path)
    ap.add_argument("--candidate-binary", required=True, type=Path)
    ap.add_argument("--native-match", action="store_true",
                    help="send M at start_match for both binaries")
    ap.add_argument("--grid", choices=("g4", "sub", "fps", "full"), default="g4")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--seed", type=int, default=20261229,
                    help="base seed for the full grid")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    reference = args.reference_binary.resolve()
    candidate = args.candidate_binary.resolve()
    if not reference.is_file() or not candidate.is_file():
        ap.error("both native binaries must exist")
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches if args.matches is not None else default_matches
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    lock0 = hash_lock.verify()
    report = {
        "reference_binary": str(reference),
        "candidate_binary": str(candidate),
        "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
        "candidate_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
        "native_match_protocol": bool(args.native_match),
        "grid": args.grid, "seeds": seeds, "matches": matches,
        "bench_lock_before": lock0, "cells": [],
    }
    started = time.time()
    for seed in seeds:
        for R in rates:
            for tau in taus:
                # Match the historical A/B convention: one seed per cell for
                # g4/sub/fps; use the full-grid offset for the full grid.
                cell_seed = seed
                if args.grid == "full":
                    cell_seed = args.seed + 1000 * rates.index(R) + taus.index(tau)
                stats, events, _ = record_reference(
                    lambda: NativeAgent(reference, send_match=args.native_match),
                    R, tau, matches, cell_seed)
                comparison = replay_native(events, candidate,
                                           send_match=args.native_match)
                cell = {
                    "seed": seed, "cell_seed": cell_seed, "R": R, "tau": tau,
                    "reference": {k: int(stats[k]) for k in
                                  ("rounds", "hits", "no_press", "oracle", "presses")},
                    **comparison,
                }
                report["cells"].append(cell)
                print(f"seed={seed} R={R} tau={tau}: reference "
                      f"{stats['hits']}/{stats['rounds']} "
                      f"update-parity={comparison['update_parity']:.6f} "
                      f"exact-rounds={comparison['exact_decision_rounds']}/"
                      f"{comparison['rounds_compared']}", flush=True)
    cells = report["cells"]
    report["summary"] = {
        "cells": len(cells),
        "rounds": sum(c["reference"]["rounds"] for c in cells),
        "reference_hits": sum(c["reference"]["hits"] for c in cells),
        "reference_no_press": sum(c["reference"]["no_press"] for c in cells),
        "update_total": sum(c["update_total"] for c in cells),
        "update_same": sum(c["update_same"] for c in cells),
        "rounds_compared": sum(c["rounds_compared"] for c in cells),
        "exact_decision_rounds": sum(c["exact_decision_rounds"] for c in cells),
        "wall_seconds": time.time() - started,
    }
    report["summary"]["update_parity"] = report["summary"]["update_same"] / max(
        1, report["summary"]["update_total"])
    report["summary"]["exact_decision_round_rate"] = (
        report["summary"]["exact_decision_rounds"] /
        max(1, report["summary"]["rounds_compared"]))
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = report["bench_lock_before"] == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"summary": report["summary"],
                                "bench_unchanged": report["bench_unchanged"]}),
                     ensure_ascii=False), flush=True)
    if not report["bench_unchanged"]:
        raise SystemExit("bench lock changed")
    return 0 if (report["summary"]["update_parity"] == 1.0 and
                 report["summary"]["exact_decision_round_rate"] == 1.0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
