#!/usr/bin/env python3
"""Protocol parity between a reference agent and the C -DFF_TEST harness.

A reference run records every protocol call.  The C harness is then replayed
on that exact recording, including the original feedback values.  This avoids
the common invalid comparison in which two different press decisions cause two
simulators to generate different observations.

For a native self-check, use --self-native: record a C run and replay it in a
second C process.  For a Python/C comparison, use --python-agent.  In the
latter case a low parity result identifies an algorithmic difference; it is
not, by itself, a claim that either implementation is wrong.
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
from bench import physics_sim as ps  # noqa: E402
from bench import hash_lock  # noqa: E402
from evaluate_agent import NativeAgent, grid_spec, json_safe, load_agent  # noqa: E402


def _float_or_none(x):
    return None if x is None else float(x)


class RecordingAgent:
    """Record the bench protocol without changing the reference agent."""
    def __init__(self, agent):
        self.agent = agent
        self.events = []
        self.round_index = -1

    def start_match(self):
        self.events.append({"op": "start_match"})
        self.agent.start_match()

    def start_round(self):
        self.round_index += 1
        self.events.append({"op": "start_round", "round": self.round_index})
        self.agent.start_round()

    def set_zone(self, lo, hi):
        self.events.append({"op": "set_zone", "round": self.round_index,
                            "lo": float(lo), "hi": float(hi)})
        self.agent.set_zone(lo, hi)

    def update(self, t, pos):
        result = self.agent.update(t, pos)
        self.events.append({"op": "update", "round": self.round_index,
                            "t": float(t), "pos": _float_or_none(pos),
                            "result": _float_or_none(result)})
        return result

    def feedback(self, ts, p_reg):
        self.events.append({"op": "feedback", "round": self.round_index,
                            "ts": float(ts), "p_reg": float(p_reg)})
        self.agent.feedback(ts, p_reg)

    @property
    def tau_hat_ms(self):
        # The locked simulator only asks for this when a log is requested.
        return getattr(self.agent, "tau_hat_ms", None)

    def close(self):
        if hasattr(self.agent, "close"):
            self.agent.close()


def record_reference(factory, R, tau, matches, seed, tau_shift=None):
    recorder = RecordingAgent(factory())
    # No event log is needed for parity; in particular this avoids extra tau
    # queries on a native process, which would only add IPC noise.
    try:
        stats = ps.run_cell(lambda: recorder, R, tau, n_matches=matches, seed=seed,
                            tau_shift=tau_shift, log=None)
    finally:
        recorder.close()
    return stats, recorder.events, None


def same_decision(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= 1e-9


def replay_native(events, binary, send_match=False):
    agent = NativeAgent(binary, send_match=send_match)
    mismatches = []
    update_total = 0
    update_same = 0
    round_total = 0
    round_same = 0
    current_round = -1
    round_ok = True
    try:
        for event in events:
            op = event["op"]
            if op == "start_match":
                agent.start_match()
            elif op == "start_round":
                if current_round >= 0:
                    round_total += 1
                    round_same += int(round_ok)
                current_round = event["round"]
                round_ok = True
                agent.start_round()
            elif op == "set_zone":
                agent.set_zone(event["lo"], event["hi"])
            elif op == "feedback":
                agent.feedback(event["ts"], event["p_reg"])
            elif op == "update":
                actual = agent.update(event["t"], event["pos"])
                update_total += 1
                ok = same_decision(event["result"], actual)
                update_same += int(ok)
                round_ok &= ok
                if not ok and len(mismatches) < 20:
                    mismatches.append({"round": event["round"], "t": event["t"],
                                       "pos": event["pos"], "reference": event["result"],
                                       "native": actual})
            else:
                raise ValueError(f"unknown protocol operation: {op}")
        if current_round >= 0:
            round_total += 1
            round_same += int(round_ok)
    finally:
        agent.close()
    return {
        "events": len(events), "update_total": update_total, "update_same": update_same,
        "update_parity": update_same / max(1, update_total),
        "rounds_compared": round_total, "exact_decision_rounds": round_same,
        "exact_decision_round_rate": round_same / max(1, round_total),
        "mismatch_samples": mismatches,
    }


def main():
    ap = argparse.ArgumentParser()
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--python-agent", type=Path)
    source.add_argument("--self-native", action="store_true",
                        help="record and replay the same native binary (transport self-test)")
    ap.add_argument("--native-match", action="store_true",
                    help="send M at start_match for both recording and replay")
    ap.add_argument("--native-binary", required=True, type=Path)
    ap.add_argument("--grid", choices=("g4", "sub", "fps", "full"), default="g4")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--seed", type=int, default=20261229)
    ap.add_argument("--tau-shift", default=None, help="match,round,delta_ms")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    native_path = args.native_binary.resolve()
    if not native_path.is_file():
        ap.error(f"native binary does not exist: {native_path}")
    if args.self_native:
        reference_path = native_path
        reference_backend = "native-c-via-ipc"
        reference_factory = lambda: NativeAgent(native_path, send_match=args.native_match)
    else:
        reference_path = args.python_agent.resolve()
        reference_backend = "python"
        reference_module = load_agent(reference_path)
        reference_factory = lambda: reference_module.Agent()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches if args.matches is not None else default_matches
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    tau_shift = None
    if args.tau_shift:
        m, r, d = args.tau_shift.split(",")
        tau_shift = (int(m), int(r), float(d))
    lock0 = hash_lock.verify()
    report = {
        "reference": str(reference_path), "reference_backend": reference_backend,
        "reference_sha256": hashlib.sha256(reference_path.read_bytes()).hexdigest(),
        "native_binary": str(native_path),
        "native_sha256": hashlib.sha256(native_path.read_bytes()).hexdigest(),
        "native_match_protocol": bool(args.native_match),
        "grid": args.grid, "seeds": seeds, "matches": matches, "seed": args.seed,
        "tau_shift": tau_shift, "bench_lock_before": lock0, "cells": [],
    }
    started = time.time()
    for seed in seeds:
        for i, R in enumerate(rates):
            for j, tau in enumerate(taus):
                cell_seed = args.seed + 1000 * i + j if args.grid == "full" else seed
                stats, events, _ = record_reference(reference_factory, R, tau, matches,
                                                    cell_seed, tau_shift)
                comparison = replay_native(events, native_path, send_match=args.native_match)
                cell = {"seed": seed, "cell_seed": cell_seed, "R": R, "tau": tau,
                        "reference": {k: int(stats[k]) for k in
                                      ("rounds", "hits", "no_press", "oracle", "presses")},
                        **comparison}
                report["cells"].append(cell)
                print(f"seed={seed} R={R} tau={tau}: reference {stats['hits']}/{stats['rounds']} "
                      f"update-parity={comparison['update_parity']:.6f} "
                      f"exact-rounds={comparison['exact_decision_rounds']}/"
                      f"{comparison['rounds_compared']}", flush=True)
    cells = report["cells"]
    report["summary"] = {
        "cells": len(cells),
        "rounds": sum(c["reference"]["rounds"] for c in cells),
        "reference_hits": sum(c["reference"]["hits"] for c in cells),
        "reference_no_press": sum(c["reference"]["no_press"] for c in cells),
        "update_total": sum(c["update_total"] for c in cells),
        "update_same": sum(c["update_same"] for c in cells),
        "rounds_compared": sum(c["rounds_compared"] for c in cells),
        "exact_decision_rounds": sum(c["exact_decision_rounds"] for c in cells),
        "wall_seconds": time.time() - started,
    }
    report["summary"]["update_parity"] = report["summary"]["update_same"] / max(
        1, report["summary"]["update_total"])
    report["summary"]["exact_decision_round_rate"] = report["summary"]["exact_decision_rounds"] / max(
        1, report["summary"]["rounds_compared"])
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = report["bench_lock_before"] == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({"summary": report["summary"],
                                "bench_unchanged": report["bench_unchanged"]}), ensure_ascii=False), flush=True)
    if not report["bench_unchanged"]:
        raise SystemExit("bench lock changed")


if __name__ == "__main__":
    main()
