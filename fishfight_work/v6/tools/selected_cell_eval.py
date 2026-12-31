#!/usr/bin/env python3
"""Compact A/B replay of explicitly selected frozen-benchmark cells.

This is a diagnostic harness only.  It calls the original physics_sim.run_cell
and does not change the bench, thresholds, or agent protocol.  Each replay uses
the same cell seed; later random draws can diverge after different press times,
so this is not a paired-scenario estimator.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

V6 = Path(__file__).resolve().parents[1]
FW = V6.parent
sys.path.insert(0, str(FW / "recovered_bench" / "fishbot"))
sys.path.insert(0, str(V6 / "tools"))
from bench import hash_lock, physics_sim as ps  # noqa: E402
from evaluate_agent import NativeAgent, json_safe  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, action="append", required=True)
    ap.add_argument("--cell", action="append", required=True,
                    help="seed:R:tau_ms[:matches], repeatable")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    lock0 = hash_lock.verify()
    report = {"scope": "selected original-bench diagnostic cells; not holdout evidence",
              "cells": [], "bench_lock_before": lock0}
    for spec in args.cell:
        parts = [float(x) for x in spec.split(":")]
        if len(parts) not in (3, 4):
            ap.error("cell must be seed:R:tau_ms[:matches]")
        seed = int(parts[0])
        read_rate = parts[1]
        tau_ms = parts[2]
        matches = int(parts[3]) if len(parts) == 4 else 10
        entry = {"seed": seed, "R": read_rate, "tau_ms": tau_ms, "matches": matches,
                 "runs": []}
        for binary in args.binary:
            binary = binary.resolve()
            log = []
            def factory():
                return NativeAgent(binary, send_match=True)
            stats = ps.run_cell(factory, read_rate, tau_ms, n_matches=matches,
                                seed=seed, log=log)
            entry["runs"].append({
                "binary": str(binary), "stats": stats,
                "misses": [x for x in log if not x["hit"]],
            })
            print(f"seed={seed} R={read_rate} tau={tau_ms} {binary.name}: "
                  f"{stats['hits']}/{stats['rounds']} no_press={stats['no_press']}", flush=True)
        report["cells"].append(entry)
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = lock0 == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"cells": len(report["cells"]),
                                "bench_unchanged": report["bench_unchanged"]})))
    return 0 if report["bench_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
