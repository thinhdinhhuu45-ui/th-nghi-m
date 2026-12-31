#!/usr/bin/env python3
"""Label simulator misses against the locked oracle; no bench modification."""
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
from evaluate_agent import NativeAgent, grid_spec, json_safe  # noqa: E402

class ScopedNativeAgent(NativeAgent):
    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--grid", choices=("g4", "sub", "fps"), default="g4")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches or default_matches
    binary = args.binary.resolve()
    lock0 = hash_lock.verify()
    rows = []
    totals = dict(rounds=0, hits=0, no_press=0, oracle=0)
    for seed in [int(x) for x in args.seeds.split(",") if x.strip()]:
        for R in rates:
            for tau in taus:
                log = []
                def factory():
                    return ScopedNativeAgent(binary, send_match=True)
                st = ps.run_cell(factory, R, tau, n_matches=matches, seed=seed, log=log)
                for k in totals:
                    totals[k] += int(st[k])
                for x in log:
                    if not x["hit"]:
                        rows.append({"seed": seed, "R": R, "tau_ms": tau, **x})
    report = {
        "scope": "locked physics simulation, not real play",
        "binary": str(binary), "grid": args.grid, "seeds": args.seeds,
        "matches_per_cell": matches, "totals": totals,
        "oracle_gap_rounds": totals["oracle"] - totals["hits"],
        "misses": rows,
        "miss_by_mode": {},
        "miss_by_round": {},
        "bench_lock_before": lock0, "bench_unchanged": lock0 == hash_lock.verify(),
    }
    for x in rows:
        report["miss_by_mode"][x["mode"]] = report["miss_by_mode"].get(x["mode"], 0) + 1
        report["miss_by_round"][str(x["r"])] = report["miss_by_round"].get(str(x["r"]), 0) + 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({k: report[k] for k in
        ("totals", "oracle_gap_rounds", "miss_by_mode", "miss_by_round", "bench_unchanged")}), ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
