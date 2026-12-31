#!/usr/bin/env python3
"""Reproducible convergence trace for the native C agent.

The simulator and its random-number sequence are used unchanged.  The extra D
command is a read-only diagnostic extension of the development C harness; it
does not participate in agent decisions.  This is a simulation diagnostic,
not a real-play or Windows proof.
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
from evaluate_agent import NativeAgent, json_safe  # noqa: E402


FIELDS = [
    "tau", "lo", "hi", "sigma", "n_ivals", "n_cand", "feedback_have",
    "feedback_lo", "feedback_hi", "feedback_sigma", "lat_lo", "lat_hi",
    "lat_sigma", "consistent", "relock", "plan_have", "plan_type", "plan_dj",
    "plan_ts", "plan_score", "n_obs", "b", "rms", "span", "n_good",
]


class DebugNativeAgent(NativeAgent):
    def __init__(self, binary: Path):
        super().__init__(binary, send_match=True)
        self.match_index = -1
        self.round_index = -1
        self.traces = {}

    def start_match(self):
        super().start_match()
        self.match_index += 1
        self.round_index = -1

    def start_round(self):
        super().start_round()
        self.round_index += 1

    def _capture(self):
        if self.p.stdout is None:
            return
        self._send("D")
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("native debug process exited")
        parts = line.split()
        if not parts or parts[0] != "D" or len(parts) != len(FIELDS) + 1:
            raise RuntimeError(f"bad native debug line: {line!r}")
        self.traces[(self.match_index, self.round_index)] = {
            k: float(v) for k, v in zip(FIELDS, parts[1:])
        }

    def feedback(self, ts, p_reg):
        super().feedback(ts, p_reg)
        self._capture()

    @property
    def tau_hat_ms(self):
        value = super().tau_hat_ms
        self._capture()
        return value

    def close(self):
        super().close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--show-trial", type=int, default=None)
    args = ap.parse_args()
    binary = args.binary.resolve()
    lock0 = hash_lock.verify()
    rates, taus = ps.default_grid()
    rng = random.Random(args.seed)
    after = [0.0] * 15
    cnt = [0] * 15
    tau_err = [[] for _ in range(15)]
    recovery = []
    trials = []
    started = time.time()
    for n in range(args.trials):
        R = rng.choice(rates)
        tau = rng.choice(taus)
        delta = rng.uniform(20, 40) * rng.choice([-1, 1])
        if tau + delta < 5:
            delta = abs(delta)
        if tau + delta > 80:
            delta = -abs(delta)
        sm, sr = 3, rng.randrange(0, 5)
        cell_seed = rng.getrandbits(32)
        agents = []
        log = []

        def factory():
            a = DebugNativeAgent(binary)
            agents.append(a)
            return a

        try:
            stats = ps.run_cell(factory, R, tau, n_matches=7, seed=cell_seed,
                                tau_shift=(sm, sr, delta), log=log)
        finally:
            for a in agents:
                a.close()
        idx = [i for i, x in enumerate(log) if (x["m"], x["r"]) >= (sm, sr)]
        hits = [log[i]["hit"] for i in idx][:15]
        for k, h in enumerate(hits):
            after[k] += h
            cnt[k] += 1
            th = log[idx[k]]["tau_hat_ms"]
            if th is not None:
                tau_err[k].append(abs(th - (tau + delta)))
        rr = 15
        for k in range(len(hits)):
            if all(hits[k:]):
                rr = k
                break
        recovery.append(rr)
        trace = []
        if agents:
            for (m, r), values in sorted(agents[0].traces.items()):
                trace.append({"m": m, "r": r, **values})
        trials.append({
            "trial": n, "R": R, "tau_ms": tau, "delta_ms": delta,
            "shift_match": sm, "shift_round": sr, "cell_seed": cell_seed,
            "hits": hits, "recovery": rr, "sim_log": log, "agent_traces": trace,
        })
        if (n + 1) % 10 == 0:
            print(f"completed {n+1}/{args.trials} trials", flush=True)
    curve = [after[k] / max(cnt[k], 1) for k in range(15)]
    conv = None
    for k in range(15):
        if all(c >= 0.98 for c in curve[k:]):
            conv = k
            break
    summary = {
        "seed": args.seed, "n_trials": args.trials,
        "hit_after_shift": [round(x, 4) for x in curve],
        "tau_err_ms_median": [round(sorted(x)[len(x)//2], 2) if x else None for x in tau_err],
        "recovery_rounds_p98": float(__import__("numpy").percentile(recovery, 98)),
        "recovery_rounds_mean": float(sum(recovery) / len(recovery)),
        "rounds_to_98pct": conv,
    }
    report = {
        "scope": "locked physics simulation; diagnostic D commands are read-only",
        "binary": str(binary), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "summary": summary, "trials": trials,
        "bench_lock_before": lock0, "bench_lock_after": hash_lock.verify(),
        "bench_unchanged": lock0 == hash_lock.verify(), "wall_seconds": time.time() - started,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"summary": summary, "bench_unchanged": report["bench_unchanged"]}), ensure_ascii=False))
    worst = sorted(trials, key=lambda x: (-x["recovery"], -sum(not h for h in x["hits"])))[:8]
    for x in worst:
        print("worst", x["trial"], "R", x["R"], "tau", x["tau_ms"], "delta", round(x["delta_ms"], 3),
              "recovery", x["recovery"], "hits", x["hits"])
    if args.show_trial is not None:
        x = trials[args.show_trial]
        print(json.dumps(json_safe(x), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
