#!/usr/bin/env python3
"""Check the two recovered Python agents without changing either one.

Usage: python agent_regression.py --agent /path/to/agent.py --out result.json
The time-offset replay is the same protocol as the locked bench smoke test.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import sys

WORK = Path(__file__).resolve().parents[2]
BENCH = WORK / "recovered_bench" / "fishbot"
sys.path.insert(0, str(BENCH))
from bench import physics_sim as ps  # noqa: E402


def load(path):
    spec = importlib.util.spec_from_file_location("agent_regression_target", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def replay(Agent, R, tau_ms, seed, t_off, n_matches=1):
    modes = ("60", "120", "drops", "uncapped")
    tau = tau_ms / 1000.0
    rng = random.Random(seed + int(R * 7 + tau_ms * 3))
    ag = Agent()
    out = []
    for m in range(n_matches):
        mp = ps.MatchParams(rng)
        ag.start_match()
        for r in range(5):
            d_cap = min(rng.uniform(0.001, 0.008), tau * 0.5)
            d_in = tau - d_cap
            v, zone = mp.round(r, rng)
            sim = ps.RoundSim(rng, v, zone, modes[m % 4], d_cap, d_in)
            ag.start_round()
            ag.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
            t = rng.uniform(0, 1 / R)
            pressed = None
            while t < 7:
                ts = ag.update(t + t_off, sim.observe(t))
                if ts is not None:
                    pressed = max(ts - t_off, t)
                    break
                t += (1 / R) * rng.uniform(0.9, 1.1) + (rng.uniform(0.005, 0.03) if rng.random() < 0.01 else 0)
            if pressed is None:
                out.append((None, None))
                continue
            hit, preg, treg = sim.press(pressed)
            ag.feedback(pressed + t_off, preg + rng.gauss(0, 0.001))
            out.append((bool(hit), pressed))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    path = args.agent.resolve()
    mod = load(path)
    cells = [(120, 27.5, 1), (60, 50.0, 2), (240, 5.0, 3)]
    comparisons = []
    for R, tau, seed in cells:
        a = replay(mod.Agent, R, tau, seed, 0.0)
        b = replay(mod.Agent, R, tau, seed, 4500.0)
        same = True
        for (ha, ta), (hb, tb) in zip(a, b):
            if ha != hb or (ta is not None and tb is not None and abs(ta - tb) > 1e-5) or ((ta is None) != (tb is None)):
                same = False
        comparisons.append({"R": R, "tau_ms": tau, "seed": seed,
                            "hits_offset_0": sum(h is True for h, _ in a),
                            "hits_offset_4500": sum(h is True for h, _ in b),
                            "same_decisions": same,
                            "offset_0": a, "offset_4500": b})
    le = mod.LatencyEstimator()
    for k in range(8):
        le.add(0.025 + 0.0004 * k, 0.035 - 0.0003 * k, 0.001)
    tau0 = le.tau
    le.add(0.062, 0.072, 0.001)
    tau1 = le.tau
    le.add(0.026, 0.034, 0.001)
    tau2 = le.tau
    le.add(0.062, 0.072, 0.001)
    le.add(0.063, 0.071, 0.001)
    tau3 = le.tau
    result = {
        "agent": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "time_offset": comparisons,
        "all_time_offset_invariant": all(x["same_decisions"] for x in comparisons),
        "lag_spike_ms": [1000 * tau0, 1000 * tau1, 1000 * tau2, 1000 * tau3],
        "single_spike_unchanged": abs(tau1 - tau0) < 1e-12,
        "confirmed_relock_ms": 1000 * tau3,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
