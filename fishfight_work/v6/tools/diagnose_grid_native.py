#!/usr/bin/env python3
"""Trace selected native grid cells without changing the frozen simulator."""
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
from evaluate_agent import grid_spec, json_safe  # noqa: E402
from diagnose_convergence_native import DebugNativeAgent  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--grid", choices=("g4", "sub", "fps"), default="g4")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--cells", default=None,
                    help="optional comma-separated seed:R:tau_ms cell selection")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches or default_matches
    selected = None
    if args.cells:
        selected = {tuple(float(y) for y in x.split(":")) for x in args.cells.split(",") if x.strip()}
    binary = args.binary.resolve()
    lock0 = hash_lock.verify()
    cells = []
    miss_details = []
    for seed in [int(x) for x in args.seeds.split(",") if x.strip()]:
        for R in rates:
            for tau in taus:
                if selected is not None and (float(seed), float(R), float(tau)) not in selected:
                    continue
                agents = []
                log = []
                def factory():
                    a = DebugNativeAgent(binary)
                    agents.append(a)
                    return a
                try:
                    stats = ps.run_cell(factory, R, tau, n_matches=matches, seed=seed, log=log)
                finally:
                    for a in agents:
                        a.close()
                cell = {"seed": seed, "R": R, "tau_ms": tau, "stats": stats,
                        "misses": [x for x in log if not x["hit"]]}
                cells.append(cell)
                if cell["misses"]:
                    traces = {}
                    if agents:
                        traces = {(t["m"], t["r"]): t for t in agents[0].traces.values()} if False else agents[0].traces
                    details = []
                    for x in cell["misses"]:
                        key = (x["m"], x["r"])
                        related = []
                        for k in range(max(0, key[1]-3), key[1]+1):
                            if (x["m"], k) in traces:
                                related.append({"m": x["m"], "r": k, **traces[(x["m"], k)]})
                        details.append({"sim": x, "agent_traces": related})
                    miss_details.append({"seed": seed, "R": R, "tau_ms": tau, "details": details})
                print(f"seed={seed} R={R} tau={tau}: {stats['hits']}/{stats['rounds']}", flush=True)
    report = {"binary": str(binary), "grid": args.grid, "seeds": args.seeds,
              "matches": matches, "cells": cells, "miss_details": miss_details,
              "bench_lock_before": lock0, "bench_lock_after": hash_lock.verify(),
              "bench_unchanged": lock0 == hash_lock.verify()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"cells": len(cells), "miss_cells": len(miss_details),
                                "misses": sum(len(c["misses"]) for c in cells),
                                "bench_unchanged": report["bench_unchanged"]})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
