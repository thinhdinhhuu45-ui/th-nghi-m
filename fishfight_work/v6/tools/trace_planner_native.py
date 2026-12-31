#!/usr/bin/env python3
"""Read-only per-update planner trace for selected native simulation cells.

The locked simulator is imported unchanged.  The extra D command is only a
read-only diagnostic extension of the development C harness; it does not
participate in agent decisions.  This is not real-play evidence.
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
from diagnose_convergence_native import FIELDS  # noqa: E402


class PlannerNativeAgent(NativeAgent):
    def __init__(self, binary: Path, planner_debug: bool = False):
        super().__init__(binary, send_match=True)
        self.match_index = -1
        self.round_index = -1
        self.histories = {}
        self.feedbacks = {}
        self.planner_debug = planner_debug
        self.zone = (0.4, 0.6)

    def start_match(self):
        super().start_match()
        self.match_index += 1
        self.round_index = -1

    def start_round(self):
        super().start_round()
        self.round_index += 1
        self.histories[(self.match_index, self.round_index)] = []

    def set_zone(self, lo, hi):
        super().set_zone(lo, hi)
        self.zone = (lo, hi)

    def _debug(self):
        if self.p.stdout is None:
            return None
        self._send("D")
        line = self.p.stdout.readline()
        parts = line.split()
        if not parts or parts[0] != "D" or len(parts) != len(FIELDS) + 1:
            raise RuntimeError(f"bad native debug line: {line!r}")
        return {k: float(v) for k, v in zip(FIELDS, parts[1:])}

    def feedback(self, ts, p_reg):
        super().feedback(ts, p_reg)
        trace = self._debug()
        if trace is not None:
            self.feedbacks[(self.match_index, self.round_index)] = {
                "ts": ts, "p_reg": p_reg, **trace,
            }

    def update(self, t, pos):
        value = "none" if pos is None else f"{pos:.17g}"
        self._send(f"U {t:.17g} {value}")
        ts = self._read()
        returned = None if ts < 0 else ts
        trace = self._debug()
        if self.planner_debug and trace is not None:
            self._send("X")
            line = self.p.stdout.readline()
            parts = line.split()
            names = ("planner_have_best", "planner_best_score", "planner_best_ts",
                     "planner_best_type", "planner_fc", "planner_need",
                     "planner_t_rel", "planner_lock", "planner_nf")
            if not parts or parts[0] != "X" or len(parts) != len(names) + 1:
                raise RuntimeError(f"bad native planner debug line: {line!r}")
            trace.update({k: float(v) for k, v in zip(names, parts[1:])})
            self._send("Y")
            line = self.p.stdout.readline()
            parts = line.split()
            names = ("planner_P", "planner_sub", "planner_delta", "planner_s_time",
                     "planner_phi", "planner_T0", "planner_have_sub")
            if not parts or parts[0] != "Y" or len(parts) != len(names) + 1:
                raise RuntimeError(f"bad native planner state line: {line!r}")
            trace.update({k: float(v) for k, v in zip(names, parts[1:])})
        if trace is not None:
            self.histories[(self.match_index, self.round_index)].append({
                "t": t, "pos": pos, "returned_ts": returned,
                "zone_lo": self.zone[0], "zone_hi": self.zone[1], **trace,
            })
        return returned

    def close(self):
        super().close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--R", type=float, required=True)
    ap.add_argument("--tau-ms", type=float, required=True)
    ap.add_argument("--matches", type=int, default=20)
    ap.add_argument("--planner-debug", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    lock0 = hash_lock.verify()
    agents = []
    log = []

    def factory():
        agent = PlannerNativeAgent(args.binary.resolve(), planner_debug=args.planner_debug)
        agents.append(agent)
        return agent

    try:
        stats = ps.run_cell(factory, args.R, args.tau_ms,
                            n_matches=args.matches, seed=args.seed, log=log)
    finally:
        for agent in agents:
            agent.close()
    misses = []
    for item in log:
        if item["hit"]:
            continue
        key = (item["m"], item["r"])
        misses.append({"sim": item, "updates": agents[0].histories.get(key, [])})
    report = {
        "scope": "locked simulation; per-update D diagnostics are read-only",
        "binary": str(args.binary.resolve()), "seed": args.seed, "R": args.R,
        "tau_ms": args.tau_ms, "matches": args.matches, "stats": stats,
        "misses": misses, "bench_lock_before": lock0,
        "bench_lock_after": hash_lock.verify(),
        "bench_unchanged": lock0 == hash_lock.verify(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"stats": stats, "misses": len(misses),
                                "bench_unchanged": report["bench_unchanged"]})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
