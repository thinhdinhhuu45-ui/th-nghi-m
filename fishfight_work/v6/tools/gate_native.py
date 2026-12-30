#!/usr/bin/env python3
"""Run the locked G3b convergence gate against a native C agent.

This is deliberately an external driver: the files under recovered_bench are
read-only inputs.  The simulator's own run_convergence implementation and its
thresholds are used unchanged.  Development runs accept only seeds 1--6;
held-out seeds are not exposed by this development tool.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

WORK = Path(__file__).resolve().parents[2]
BENCH = WORK / "recovered_bench" / "fishbot"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import hash_lock, physics_sim as ps  # noqa: E402
from evaluate_agent import NativeAgent, json_safe  # noqa: E402


class ScopedNativeAgent(NativeAgent):
    """Close the subprocess when run_cell drops its last agent reference."""

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True, type=Path)
    ap.add_argument("--native-match", action="store_true",
                    help="send M at start_match (for ports with match-scoped state)")
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--seed", type=int, choices=range(1, 7), default=1,
                    help="development seed only (1--6)")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    if args.trials < 1:
        ap.error("--trials must be positive")
    binary = args.binary.resolve()
    if not binary.is_file():
        ap.error(f"native binary does not exist: {binary}")

    lock0 = hash_lock.verify()
    started = time.time()
    report = {
        "label": "native_g3b",
        "backend": "native-c-via-ipc",
        "binary": str(binary),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "native_match_protocol": bool(args.native_match),
        "trials": args.trials,
        "seed": args.seed,
        "bench_lock_before": lock0,
    }
    try:
        result = ps.run_convergence(
            lambda: ScopedNativeAgent(binary, send_match=args.native_match),
            n_trials=args.trials,
            seed=args.seed,
            verbose=True,
        )
        report["convergence"] = result
        report["gate"] = {
            "rounds_to_98pct": result["rounds_to_98pct"],
            "pass": (result["rounds_to_98pct"] is not None
                     and result["rounds_to_98pct"] <= 5),
        }
    finally:
        lock1 = hash_lock.verify()
        report["bench_lock_after"] = lock1
        report["bench_unchanged"] = lock0 == lock1
        report["wall_seconds"] = time.time() - started
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(json_safe(report), indent=2,
                                       ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({
        "label": report["label"],
        "seed": report["seed"],
        "trials": report["trials"],
        "convergence": report.get("convergence"),
        "gate": report.get("gate"),
        "bench_unchanged": report["bench_unchanged"],
    }), ensure_ascii=False), flush=True)
    if not report["bench_unchanged"]:
        raise SystemExit("bench lock changed")
    return 0 if report["gate"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
