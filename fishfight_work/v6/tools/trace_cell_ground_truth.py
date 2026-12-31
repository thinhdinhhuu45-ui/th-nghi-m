#!/usr/bin/env python3
"""Diagnostic replay of one locked cell with simulator ground truth attached.

This is a new test harness only.  It calls the original MatchParams, RoundSim,
and agent protocol; it does not edit the frozen bench or pass hidden state to
the agent.  Ground truth is emitted only after the round for miss analysis.
"""
from __future__ import annotations
import argparse
import bisect
import json
import random
import sys
from pathlib import Path

V6 = Path(__file__).resolve().parents[1]
FW = V6.parent
sys.path.insert(0, str(FW / "recovered_bench" / "fishbot"))
sys.path.insert(0, str(V6 / "tools"))
from bench import hash_lock, physics_sim as ps  # noqa: E402
from trace_planner_native import PlannerNativeAgent  # noqa: E402
from evaluate_agent import json_safe  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--R", type=float, required=True)
    ap.add_argument("--tau-ms", type=float, required=True)
    ap.add_argument("--matches", type=int, default=10)
    ap.add_argument("--planner-debug", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    lock0 = hash_lock.verify()
    rng = random.Random(args.seed)
    tau = args.tau_ms / 1000.0
    agents = []
    agent = PlannerNativeAgent(args.binary.resolve(), planner_debug=args.planner_debug)
    agents.append(agent)
    rows = []
    modes = ("60", "120", "drops", "uncapped")
    try:
        for m in range(args.matches):
            mp = ps.MatchParams(rng)
            mode = modes[m % len(modes)]
            agent.start_match()
            for r in range(mp.rounds):
                d_cap = min(rng.uniform(0.001, 0.008), tau * 0.5)
                d_in = tau - d_cap
                v, zone = mp.round(r, rng)
                sim = ps.RoundSim(rng, v, zone, mode, d_cap, d_in)
                agent.start_round()
                agent.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
                period = 1.0 / args.R
                t = rng.uniform(0, period)
                pressed = None
                while t < ps.T_MAX_PRESS:
                    ts = agent.update(t, sim.observe(t))
                    if ts is not None:
                        pressed = max(ts, t)
                        break
                    t += period * rng.uniform(0.9, 1.1) + (rng.uniform(0.005, 0.03) if rng.random() < 0.01 else 0.0)
                ohit = sim.oracle_hit()
                hit = False
                preg = None
                treg = None
                if pressed is not None:
                    hit, preg, treg = sim.press(pressed)
                    agent.feedback(pressed, preg + rng.gauss(0, 0.001))
                row = {
                    "m": m, "r": r, "mode": mode, "v": v, "zone": zone,
                    "hit": bool(hit), "pressed": pressed is not None,
                    "t_press": pressed, "p_reg": preg, "t_reg": treg,
                    "oracle": bool(ohit), "tau_ms": tau * 1000.0,
                    "d_cap_ms": d_cap * 1000.0, "d_in_ms": d_in * 1000.0,
                    # Hidden state is attached only after the round for analysis;
                    # it is never sent to the agent.
                    "sim_jit_ms": sim.jit * 1000.0, "sim_u0": sim.u0,
                    "updates": agent.histories.get((m, r), []),
                    "feedback": agent.feedbacks.get((m, r)),
                }
                if not hit:
                    row["ft"] = [float(x) for x in sim.ft]
                    row["fp"] = [float(x) for x in sim.fp]
                rows.append(row)
    finally:
        for a in agents:
            a.close()
    report = {
        "scope": "new diagnostic replay; original simulator functions unchanged; hidden state never sent to agent",
        "binary": str(args.binary.resolve()), "seed": args.seed, "R": args.R,
        "tau_ms": args.tau_ms, "matches": args.matches, "rows": rows,
        "bench_lock_before": lock0, "bench_lock_after": hash_lock.verify(),
        "bench_unchanged": lock0 == hash_lock.verify(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    hits = sum(x["hit"] for x in rows)
    print(json.dumps(json_safe({"rounds": len(rows), "hits": hits,
                                "misses": len(rows) - hits,
                                "bench_unchanged": report["bench_unchanged"]})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
