#!/usr/bin/env python3
"""Paired diagnostic evaluation with agent-independent random streams.

NEW test harness only: match parameters, frame schedules, capture times,
observation noise, press jitter and feedback noise use separate deterministic
streams. Two agent binaries therefore see the same scenario even when their
press times differ. This is for policy diagnosis only; selection and delivery
claims still require the original unmodified bench and holdout protocol.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

V6 = Path(__file__).resolve().parents[1]
FW = V6.parent
sys.path.insert(0, str(FW / "recovered_bench" / "fishbot"))
sys.path.insert(0, str(V6 / "tools"))
from bench import hash_lock, physics_sim as ps  # noqa: E402
from evaluate_agent import NativeAgent, grid_spec, json_safe  # noqa: E402


def stream(seed: int, *parts) -> random.Random:
    return random.Random(f"{seed}:" + ":".join(str(x) for x in parts))


def run_paired_cell(agent_factory, read_rate: float, tau_ms: float,
                    n_matches: int, seed: int, keep_rows: bool = False):
    tau = tau_ms / 1000.0
    match_rng = stream(seed, "match")
    agent = agent_factory()
    stats = dict(rounds=0, hits=0, presses=0, no_press=0, oracle=0)
    rows = []
    modes = ("60", "120", "drops", "uncapped")
    try:
        for m in range(n_matches):
            mp = ps.MatchParams(match_rng)
            mode = modes[m % len(modes)]
            agent.start_match()
            for r in range(mp.rounds):
                v, zone = mp.round(r, match_rng)
                scenario_rng = stream(seed, "scenario", m, r)
                d_cap = min(scenario_rng.uniform(0.001, 0.008), tau * 0.5)
                d_in = tau - d_cap
                sim = ps.RoundSim(scenario_rng, v, zone, mode, d_cap, d_in)
                zone_rng = stream(seed, "zone", m, r)
                agent.start_round()
                agent.set_zone(zone[0] + zone_rng.gauss(0, 0.001),
                               zone[1] + zone_rng.gauss(0, 0.001))
                capture_rng = stream(seed, "capture", m, r)
                period = 1.0 / read_rate
                t = capture_rng.uniform(0, period)
                capture_times = []
                while t < ps.T_MAX_PRESS:
                    capture_times.append(t)
                    t += period * capture_rng.uniform(0.9, 1.1) + (
                        capture_rng.uniform(0.005, 0.03) if capture_rng.random() < 0.01 else 0.0)
                sim.rng = stream(seed, "observation", m, r)
                press_rng = stream(seed, "press", m, r)
                feedback_rng = stream(seed, "feedback", m, r)
                pressed = None
                for t in capture_times:
                    ts = agent.update(t, sim.observe(t))
                    if ts is not None:
                        pressed = max(ts, t)
                        break
                stats["rounds"] += 1
                ohit = sim.oracle_hit()
                stats["oracle"] += int(ohit)
                hit = False
                preg = None
                treg = None
                if pressed is not None:
                    stats["presses"] += 1
                    sim.rng = press_rng
                    hit, preg, treg = sim.press(pressed)
                    stats["hits"] += int(hit)
                    agent.feedback(pressed, preg + feedback_rng.gauss(0, 0.001))
                else:
                    stats["no_press"] += 1
                if keep_rows:
                    rows.append({
                        "m": m, "r": r, "mode": mode, "v": v, "zone": zone,
                        "hit": bool(hit), "pressed": pressed is not None,
                        "t_press": pressed, "p_reg": preg, "t_reg": treg,
                        "oracle": bool(ohit), "tau_ms": tau_ms,
                        "ft": [float(x) for x in sim.ft] if not hit else None,
                        "fp": [float(x) for x in sim.fp] if not hit else None,
                    })
    finally:
        agent.close()
    return stats, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--native-match", action="store_true")
    ap.add_argument("--grid", choices=("g4", "sub", "fps", "full"), default="g4")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--seed", type=int, default=20261229)
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--label", default="paired")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    binary = args.binary.resolve()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches if args.matches is not None else default_matches
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    lock0 = hash_lock.verify()
    report = {
        "scope": "NEW paired diagnostic; not the frozen benchmark and not holdout evidence",
        "label": args.label, "binary": str(binary),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "grid": args.grid, "seeds": seeds, "seed": args.seed, "matches": matches,
        "bench_lock_before": lock0, "cells": [],
    }
    totals = dict(rounds=0, hits=0, no_press=0, oracle=0, presses=0)
    started = time.time()
    for seed in seeds:
        for i, R in enumerate(rates):
            for j, tau in enumerate(taus):
                cell_seed = args.seed + 1000 * i + j if args.grid == "full" else seed

                def factory():
                    return NativeAgent(binary, send_match=args.native_match)

                st, rows = run_paired_cell(factory, R, tau, matches, cell_seed, args.trace)
                for key in totals:
                    totals[key] += int(st[key])
                cell = {"seed": seed, "cell_seed": cell_seed, "R": R, "tau": tau,
                        "rounds": st["rounds"], "hits": st["hits"],
                        "hit": st["hits"] / st["rounds"], "no_press": st["no_press"],
                        "oracle": st["oracle"]}
                if args.trace:
                    cell["misses"] = [x for x in rows if not x["hit"]]
                report["cells"].append(cell)
                print(f"{args.label} seed={seed} R={R} tau={tau}: {st['hits']}/{st['rounds']} "
                      f"no_press={st['no_press']}", flush=True)
    report["totals"] = totals
    report["mean_hit"] = totals["hits"] / max(1, totals["rounds"])
    report["no_press_rate"] = totals["no_press"] / max(1, totals["rounds"])
    report["oracle_rate"] = totals["oracle"] / max(1, totals["rounds"])
    report["wall_seconds"] = time.time() - started
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = lock0 == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({k: report[k] for k in
                                ("label", "totals", "mean_hit", "no_press_rate", "oracle_rate",
                                 "wall_seconds", "bench_unchanged")}), ensure_ascii=False), flush=True)
    return 0 if report["bench_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
