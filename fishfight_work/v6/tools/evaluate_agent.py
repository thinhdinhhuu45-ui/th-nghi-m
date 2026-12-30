#!/usr/bin/env python3
"""Reproducible A/B evaluation against the locked, unmodified FishFight bench.

The bench is imported read-only from fishfight_work/recovered_bench/fishbot.
The agent is loaded from an explicit path; no agent code is merged here.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

WORK = Path(__file__).resolve().parents[2]
BENCH = WORK / "recovered_bench" / "fishbot"
sys.path.insert(0, str(BENCH))
from bench import physics_sim as ps  # noqa: E402
from bench import hash_lock  # noqa: E402


def load_agent(path: Path):
    spec = importlib.util.spec_from_file_location("fishfight_agent_under_test", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NativeAgent:
    """Drive the C harness through its existing stdin/stdout protocol.

    This measures the complete native update including IPC; it is not a claim
    that the IPC time is pure C agent CPU time.
    """
    def __init__(self, binary: Path, send_match: bool = False):
        # The original v5 harness has no match command and ignores unknown
        # lines.  New ports can opt into M so match-scoped state is reset.
        self.send_match = send_match
        self.p = subprocess.Popen([str(binary), "agent"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)

    def _send(self, line: str):
        if self.p.stdin is None or self.p.poll() is not None:
            raise RuntimeError("native agent is not running")
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def _read(self):
        if self.p.stdout is None:
            raise RuntimeError("native agent stdout is unavailable")
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f"native agent exited with {self.p.poll()}")
        return float(line.strip())

    def start_match(self):
        if self.send_match:
            self._send("M")

    def start_round(self):
        self._send("R")

    def set_zone(self, lo, hi):
        self._send(f"Z {lo:.17g} {hi:.17g}")

    def update(self, t, pos):
        value = "none" if pos is None else f"{pos:.17g}"
        self._send(f"U {t:.17g} {value}")
        ts = self._read()
        return None if ts < 0 else ts

    def feedback(self, ts, p_reg):
        self._send(f"F {ts:.17g} {p_reg:.17g}")

    @property
    def tau_hat_ms(self):
        self._send("T")
        return self._read()

    def close(self):
        try:
            self._send("Q")
            self.p.wait(timeout=5)
        except Exception:
            self.p.kill()
            self.p.wait()


class Wrap:
    """Optional live-loop faults around either Python or native agent."""
    def __init__(self, agent, rng, outlier=0.0, fpsdrop=False, dedup=False):
        self.a = agent
        self.rng = rng
        self.outlier = outlier
        self.fpsdrop = fpsdrop
        self.dedup = dedup
        self.k = 0
        self.prev = object()
        self.tlast = -1.0
        self.cpu = 0.0
        self.n_upd = 0

    def start_match(self):
        self.a.start_match()

    def start_round(self):
        self.a.start_round()
        self.prev = object()
        self.tlast = -1.0
        self.k = 0

    def set_zone(self, lo, hi):
        self.a.set_zone(lo, hi)

    def update(self, t, pos):
        self.k += 1
        if self.fpsdrop and t > 1.0 and (self.k & 1):
            return None
        if self.outlier > 0 and pos is not None and self.rng.random() < self.outlier:
            pos = self.rng.uniform(0, 1)
        if self.dedup:
            if pos is not None and pos == self.prev:
                return None
            if self.tlast >= 0 and t - self.tlast < 0.004:
                return None
            self.prev = pos
            self.tlast = t
        t0 = time.perf_counter()
        result = self.a.update(t, pos)
        self.cpu += time.perf_counter() - t0
        self.n_upd += 1
        return result

    def feedback(self, ts, p):
        self.a.feedback(ts, p)

    @property
    def tau_hat_ms(self):
        return getattr(self.a, "tau_hat_ms", None)

    def close(self):
        if hasattr(self.a, "close"):
            self.a.close()


def json_safe(value):
    """Convert NumPy scalar values produced by the locked simulator to JSON values."""
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return json_safe(value.item())
        except (ValueError, TypeError):
            pass
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def grid_spec(name: str):
    if name == "g4":
        return (60, 120, 144, 240), (15, 27.5, 40, 50, 65, 80), 10
    if name == "sub":
        return (30, 60, 120, 240, 500), (5, 27.5, 50, 80), 4
    if name == "fps":
        return (30, 45, 60, 90, 120, 240, 500), (27.5, 50), 6
    if name == "full":
        rates, taus = ps.default_grid()
        return rates, taus, 20
    raise SystemExit(f"unknown grid {name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", type=Path, help="Python agent file (omit with --native-binary)")
    ap.add_argument("--native-binary", type=Path, help="C harness built with -DFF_TEST")
    ap.add_argument("--native-match", action="store_true",
                    help="send M at start_match (for ports with match-scoped state)")
    ap.add_argument("--label", default="agent")
    ap.add_argument("--grid", choices=("g4", "sub", "fps", "full"), default="g4")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--matches", type=int, default=None)
    ap.add_argument("--seed", type=int, default=20261229, help="base seed for full grid")
    ap.add_argument("--outlier", type=float, default=0.0)
    ap.add_argument("--fpsdrop", action="store_true")
    ap.add_argument("--dedup", action="store_true")
    ap.add_argument("--tau-shift", default=None, help="match,round,delta_ms")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--convergence", type=int, default=0, help="also run G3b with this many trials")
    args = ap.parse_args()
    if bool(args.agent) == bool(args.native_binary):
        ap.error("provide exactly one of --agent or --native-binary")
    if args.native_binary:
        agent_path = args.native_binary.resolve()
        if not agent_path.is_file():
            ap.error(f"native binary does not exist: {agent_path}")
        mod = None
        backend = "native-c-via-ipc"
        new_agent = lambda: NativeAgent(agent_path, send_match=args.native_match)
    else:
        agent_path = args.agent.resolve()
        mod = load_agent(agent_path)
        backend = "python"
        new_agent = lambda: mod.Agent()
    rates, taus, default_matches = grid_spec(args.grid)
    matches = args.matches if args.matches is not None else default_matches
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    tau_shift = None
    if args.tau_shift:
        a, b, c = args.tau_shift.split(",")
        tau_shift = (int(a), int(b), float(c))
    lock0 = hash_lock.verify()
    report = {
        "label": args.label,
        "backend": backend,
        "agent": str(agent_path),
        "agent_sha256": hashlib.sha256(agent_path.read_bytes()).hexdigest(),
        "grid": args.grid,
        "seeds": seeds,
        "matches": matches,
        "seed": args.seed,
        "outlier": args.outlier,
        "fpsdrop": args.fpsdrop,
        "dedup": args.dedup,
        "tau_shift": tau_shift,
        "bench_lock_before": lock0,
        "cells": [],
    }
    totals = dict(rounds=0, hits=0, no_press=0, oracle=0, presses=0)
    cpu = [0.0, 0]
    started = time.time()
    # For g4/sub/fps, preserve the historical A/B convention: the same seed is
    # used for every R/tau cell within one seed. For full, use run_grid's seeds.
    for seed in seeds:
        for i, R in enumerate(rates):
            for j, tau in enumerate(taus):
                cell_seed = args.seed + 1000 * i + j if args.grid == "full" else seed
                wraps = []
                def factory():
                    w = Wrap(new_agent(), random.Random(seed * 7919 + R * 31 + int(tau * 10)),
                             args.outlier, args.fpsdrop, args.dedup)
                    wraps.append(w)
                    return w
                log = [] if tau_shift else None
                st = ps.run_cell(factory, R, tau, n_matches=matches, seed=cell_seed,
                                 tau_shift=tau_shift, log=log)
                for key in totals:
                    totals[key] += int(st[key])
                for w in wraps:
                    cpu[0] += w.cpu
                    cpu[1] += w.n_upd
                    w.close()
                cell = {"seed": seed, "cell_seed": cell_seed, "R": R, "tau": tau,
                        "rounds": int(st["rounds"]), "hits": int(st["hits"]),
                        "hit": float(st["hits"]) / int(st["rounds"]), "no_press": int(st["no_press"]),
                        "oracle": int(st["oracle"])}
                report["cells"].append(cell)
                print(f"{args.label} seed={seed} R={R} tau={tau}: {st['hits']}/{st['rounds']} "
                      f"no_press={st['no_press']}", flush=True)
    report["totals"] = totals
    report["mean_hit"] = totals["hits"] / totals["rounds"]
    report["no_press_rate"] = totals["no_press"] / totals["rounds"]
    report["oracle_rate"] = totals["oracle"] / totals["rounds"]
    report["agent_cpu_us_per_update"] = 1e6 * cpu[0] / max(1, cpu[1])
    report["wall_seconds"] = time.time() - started
    if args.convergence:
        if mod is None:
            ap.error("--convergence is currently supported for Python agents only")
        report["convergence"] = ps.run_convergence(lambda: mod.Agent(), n_trials=args.convergence,
                                                   seed=args.seed, verbose=True)
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = report["bench_lock_before"] == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(json_safe(report), indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(json_safe({k: report[k] for k in ("label", "backend", "totals", "mean_hit", "no_press_rate",
                                               "oracle_rate", "agent_cpu_us_per_update", "wall_seconds",
                                               "bench_unchanged")}), ensure_ascii=False), flush=True)
    if not report["bench_unchanged"]:
        raise SystemExit("bench lock changed")


if __name__ == "__main__":
    main()
