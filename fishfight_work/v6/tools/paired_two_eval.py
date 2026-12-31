#!/usr/bin/env python3
"""Paired two-policy diagnostic on agent-independent random streams.

Both native agents receive exactly the same capture times and observations for
a round.  Press and feedback noise have separate deterministic streams with
the same seed for each policy.  This isolates policy differences that the
original bench's shared random stream can obscure after a different press
time.  It is a NEW diagnostic, not the frozen bench or holdout evidence.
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary-a", type=Path, required=True)
    ap.add_argument("--binary-b", type=Path, required=True)
    ap.add_argument("--grid", choices=("g4", "sub", "fps", "full"), default="g4")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--seed", type=int, default=20261229)
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--cell", action="append", default=None,
                    help="optional seed:R:tau_ms selection, repeatable")
    ap.add_argument("--label", default="paired_two")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    binary_a, binary_b = args.binary_a.resolve(), args.binary_b.resolve()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches if args.matches is not None else default_matches
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    selected = None
    if args.cell:
        selected = {tuple(float(y) for y in x.split(":")) for x in args.cell}
    lock0 = hash_lock.verify()
    report = {
        "scope": "NEW paired two-policy diagnostic; not the frozen benchmark or holdout",
        "label": args.label, "binary_a": str(binary_a), "binary_b": str(binary_b),
        "sha256_a": hashlib.sha256(binary_a.read_bytes()).hexdigest(),
        "sha256_b": hashlib.sha256(binary_b.read_bytes()).hexdigest(),
        "grid": args.grid, "seeds": seeds, "seed": args.seed, "matches": matches,
        "cells": [], "bench_lock_before": lock0,
    }
    totals = {k: { "rounds": 0, "hits": 0, "no_press": 0, "oracle": 0, "presses": 0}
              for k in ("a", "b")}
    paired = dict(a_only=0, b_only=0, both=0, neither=0)
    started = time.time()
    for seed in seeds:
        for i, R in enumerate(rates):
            for j, tau_ms in enumerate(taus):
                if selected is not None and (float(seed), float(R), float(tau_ms)) not in selected:
                    continue
                cell_seed = args.seed + 1000 * i + j if args.grid == "full" else seed
                tau = tau_ms / 1000.0
                agents = [NativeAgent(binary_a, send_match=True),
                          NativeAgent(binary_b, send_match=True)]
                cell = {k: dict(rounds=0, hits=0, no_press=0, oracle=0, presses=0)
                        for k in ("a", "b")}
                rows = []
                match_rng = stream(cell_seed, "match")
                try:
                    for m in range(matches):
                        mp = ps.MatchParams(match_rng)
                        mode = ("60", "120", "drops", "uncapped")[m % 4]
                        for agent in agents:
                            agent.start_match()
                        for r in range(mp.rounds):
                            v, zone = mp.round(r, match_rng)
                            scenario_rng = stream(cell_seed, "scenario", m, r)
                            d_cap = min(scenario_rng.uniform(0.001, 0.008), tau * 0.5)
                            sim = ps.RoundSim(scenario_rng, v, zone, mode,
                                              d_cap, tau - d_cap)
                            capture_rng = stream(cell_seed, "capture", m, r)
                            period = 1.0 / R
                            t = capture_rng.uniform(0, period)
                            captures = []
                            while t < ps.T_MAX_PRESS:
                                captures.append(t)
                                t += period * capture_rng.uniform(0.9, 1.1) + (
                                    capture_rng.uniform(0.005, 0.03)
                                    if capture_rng.random() < 0.01 else 0.0)
                            obs_rng = stream(cell_seed, "observation", m, r)
                            sim.rng = obs_rng
                            observations = [(tc, sim.observe(tc)) for tc in captures]
                            zone_rng = stream(cell_seed, "zone", m, r)
                            zlo = zone[0] + zone_rng.gauss(0, 0.001)
                            zhi = zone[1] + zone_rng.gauss(0, 0.001)
                            ohit = sim.oracle_hit()
                            outcomes = []
                            details = []
                            for ai, agent in enumerate(agents):
                                key = "a" if ai == 0 else "b"
                                agent.start_round()
                                agent.set_zone(zlo, zhi)
                                pressed = None
                                for tc, pos in observations:
                                    ts = agent.update(tc, pos)
                                    if ts is not None:
                                        pressed = max(ts, tc)
                                        break
                                tau_before = agent.tau_hat_ms if args.trace else None
                                cell[key]["rounds"] += 1
                                cell[key]["oracle"] += int(ohit)
                                hit = False
                                if pressed is None:
                                    cell[key]["no_press"] += 1
                                else:
                                    cell[key]["presses"] += 1
                                    sim.rng = stream(cell_seed, "press", m, r)
                                    hit, preg, treg = sim.press(pressed)
                                    cell[key]["hits"] += int(hit)
                                    feedback_rng = stream(cell_seed, "feedback", m, r)
                                    agent.feedback(pressed, preg + feedback_rng.gauss(0, 0.001))
                                outcomes.append(bool(hit))
                                if args.trace:
                                    details.append({
                                        "pressed": pressed, "hit": bool(hit),
                                        "tau_before_ms": tau_before,
                                        "tau_hat_ms": agent.tau_hat_ms,
                                    })
                            if args.trace:
                                rows.append({
                                    "m": m, "r": r, "mode": mode, "v": v,
                                    "zone": zone, "tau_actual_ms": tau_ms,
                                    "d_cap_ms": d_cap * 1000.0,
                                    "d_in_ms": (tau - d_cap) * 1000.0,
                                    "sim_jit_ms": sim.jit * 1000.0,
                                    "a": details[0], "b": details[1],
                                })
                            if outcomes[0] and not outcomes[1]:
                                paired["a_only"] += 1
                            elif outcomes[1] and not outcomes[0]:
                                paired["b_only"] += 1
                            elif outcomes[0] and outcomes[1]:
                                paired["both"] += 1
                            else:
                                paired["neither"] += 1
                finally:
                    for agent in agents:
                        agent.close()
                for key in ("a", "b"):
                    for k, value in cell[key].items():
                        totals[key][k] += value
                cell_report = {
                    "seed": seed, "cell_seed": cell_seed, "R": R, "tau": tau_ms,
                    "a": cell["a"], "b": cell["b"],
                }
                if args.trace:
                    cell_report["rows"] = rows
                report["cells"].append(cell_report)
                print(f"{args.label} seed={seed} R={R} tau={tau_ms}: "
                      f"A={cell['a']['hits']}/{cell['a']['rounds']} "
                      f"B={cell['b']['hits']}/{cell['b']['rounds']}", flush=True)
    report["totals"] = totals
    report["paired"] = paired
    report["wall_seconds"] = time.time() - started
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = lock0 == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"label": args.label, "totals": totals,
                                "paired": paired, "wall_seconds": report["wall_seconds"],
                                "bench_unchanged": report["bench_unchanged"]})))
    return 0 if report["bench_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
