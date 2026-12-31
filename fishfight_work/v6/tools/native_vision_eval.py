#!/usr/bin/env python3
"""Evaluate a native -DFF_TEST vision harness without changing the locked bench.

The harness accepts BGRA raw files through ``vis <list>``.  This driver creates
those files only in the repo's ignored runs directory, invokes the binary, and
uses the locked ground truth/evaluator.  It is an additional test, not a replacement
for bench/run_gates.py.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

WORK = Path(__file__).resolve().parents[2]
BENCH = WORK / "recovered_bench" / "fishbot"
sys.path.insert(0, str(BENCH))
from bench import augment, hash_lock, real_eval  # noqa: E402


def parse_native(line: str):
    if "NOTFOUND" in line or "MEASURE_NULL" in line:
        return {"found": False}
    box = re.search(r"box=(-?\d+),(-?\d+),(-?\d+),(-?\d+)", line)
    vals = dict(re.findall(r"(\w+)=(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", line))
    if not box or not all(k in vals for k in ("top", "L", "needle", "zlo", "zhi")):
        return {"found": False}
    bx0, bx1, _by0, _by1 = (int(x) for x in box.groups())
    top = int(vals["top"])
    length = int(vals["L"])
    # The harness also emits the unrounded coordinates.  Use them for the
    # locked evaluator; integer display coordinates are only a fallback for
    # older logs and must not silently discard sub-pixel measurements.
    def full(name, fallback):
        return float(vals.get(name, fallback))
    return {
        "found": True,
        "bar_x0": full("full_x0", bx0), "bar_x1": full("full_x1", bx1),
        "bar_y0": full("full_y0", top), "bar_y1": full("full_y1", top + length),
        "needle_y": full("full_needle_y", top + length * float(vals["needle"])),
        "zone_top": full("full_zone_top", top + length * float(vals["zlo"])),
        "zone_bot": full("full_zone_bot", top + length * float(vals["zhi"]) - 1),
        "needle_pos": float(vals["needle"]),
        "zone_lo": float(vals["zlo"]), "zone_hi": float(vals["zhi"]),
        "conf": full("full_conf", 0.0), "score": full("full_score", 0.0),
        "_native": line,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--mode", choices=("g1", "g2", "both"), default="both")
    ap.add_argument("--per-image", type=int, default=12)
    ap.add_argument("--seed", type=int, default=20261229,
                    help="deterministic distortion seed; the original gate uses SystemRandom")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    binary = args.binary.resolve()
    if not binary.is_file():
        ap.error(f"binary not found: {binary}")
    lock0 = hash_lock.verify()
    run = WORK / "runs" / "v6_native_vision"
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    gts = json.loads((BENCH / "bench/data/real_gt.json").read_text())
    entries = []
    hidden = {}
    rng = random.Random(args.seed)

    def add_image(tag: str, src: str, img: np.ndarray, gt=None):
        name = f"{len(entries):05d}__{tag}__{src}.raw"
        path = run / name
        cv2.cvtColor(img, cv2.COLOR_BGR2BGRA).tofile(path)
        entries.append((name, path, img.shape[1], img.shape[0]))
        if gt is not None:
            hidden[name] = {"src": src, "gt": gt}

    if args.mode in ("g1", "both"):
        for src in sorted(gts):
            img = cv2.imread(str(BENCH / "bench/data/real" / src), cv2.IMREAD_COLOR)
            add_image("ORIG", src, img, gts[src])
        for src in sorted((BENCH / "bench/data/negatives").iterdir()):
            img = cv2.imread(str(src), cv2.IMREAD_COLOR)
            if img is not None:
                add_image("NEG", src.name, img)
    if args.mode in ("g2", "both"):
        # Use the locked generator itself, with a local RNG so this additional
        # measurement is reproducible.  No bench file is written.
        tmp = run / "distorted"
        tmp.mkdir()
        made = augment.make_set(str(BENCH / "bench/data/real"),
                                str(BENCH / "bench/data/real_gt.json"),
                                str(tmp), per_image=args.per_image, rng=rng)
        for fn, meta in made.items():
            img = cv2.imread(str(tmp / fn), cv2.IMREAD_COLOR)
            add_image("G2", meta["src"], img, meta["gt"])
            hidden[entries[-1][0]] = meta

    list_path = run / "list.txt"
    list_path.write_text("".join(f"{p} {w} {h}\n" for _n, p, w, h in entries))
    proc = subprocess.run([str(binary), "vis", str(list_path)],
                          capture_output=True, text=True, timeout=1800)
    lines = proc.stdout.splitlines()
    by_name = {}
    for line in lines:
        name = line.split()[0] if line.split() else ""
        by_name[name] = line
    results = []
    for name, _path, _w, _h in entries:
        line = by_name.get(name, "MISSING")
        result = parse_native(line)
        item = {"file": name, "native": line, "result": result}
        if name in hidden:
            meta = hidden[name]
            ok, detail = real_eval._check(result, meta["gt"])
            item.update(src=meta["src"], ok=bool(ok), detail=detail,
                        description=meta.get("desc"))
        elif name.split("__")[1] == "NEG":
            item["ok"] = not result.get("found", False)
            item["detail"] = {"false_positive": bool(result.get("found", False))}
        results.append(item)
    positives = [x for x in results if x.get("src") in gts and x["file"].split("__")[1] == "ORIG"]
    negatives = [x for x in results if x["file"].split("__")[1] == "NEG"]
    distorted = [x for x in results if x["file"].split("__")[1] == "G2"]
    report = {
        "binary": str(binary),
        "binary_sha256": __import__("hashlib").sha256(binary.read_bytes()).hexdigest(),
        "mode": args.mode, "seed": args.seed, "per_image": args.per_image,
        "returncode": proc.returncode, "stderr": proc.stderr,
        "bench_lock_before": lock0,
        "g1": {"ok": sum(x["ok"] for x in positives), "total": len(positives),
               "false_positives": sum(not x["ok"] for x in negatives), "negative_total": len(negatives)},
        "g2": {"ok": sum(x["ok"] for x in distorted), "total": len(distorted),
               "rate": sum(x["ok"] for x in distorted) / max(1, len(distorted))},
        "results": results,
    }
    report["bench_lock_after"] = hash_lock.verify()
    report["bench_unchanged"] = report["bench_lock_before"] == report["bench_lock_after"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (args.out.with_suffix(".log")).write_text(proc.stdout + proc.stderr)
    print(json.dumps({k: report[k] for k in ("binary", "returncode", "g1", "g2", "bench_unchanged")},
                     ensure_ascii=False), flush=True)
    return 0 if proc.returncode == 0 and report["bench_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
