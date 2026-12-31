#!/usr/bin/env python3
"""Additional acceptance check for the supplied real-machine images.

The locked bench is read-only.  The native vision harness is invoked through
its existing BGRA `vis` protocol; supplied occlusion flags are passed to the
original real_eval checker.  This is one-frame vision evidence only, not a
real-play, latency, Windows-runtime, or ceiling proof.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

import cv2

V6 = Path(__file__).resolve().parents[1]
FW = V6.parent
sys.path.insert(0, str(FW / "recovered_bench" / "fishbot"))
sys.path.insert(0, str(V6 / "tools"))
from bench import hash_lock, real_eval  # noqa: E402
from native_vision_eval import parse_native  # noqa: E402


def transformed_crop_gt(gt, x0=1470, y0=260):
    out = dict(gt)
    out["bar_x"] = [gt["bar_x"][0] - x0, gt["bar_x"][1] - x0]
    out["bar_y"] = [gt["bar_y"][0] - y0, gt["bar_y"][1] - y0]
    out["needle_band"] = [gt["needle_band"][0] - y0, gt["needle_band"][1] - y0]
    out["needle_y"] = gt["needle_y"] - y0
    out["zone"] = [gt["zone"][0] - y0, gt["zone"][1] - y0]
    out["img_wh"] = [142, 720]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    binary = args.binary.resolve()
    data = V6 / "data" / "machine_real"
    full_name = "MAY_THAT_2026-12-30_1920x1200.png"
    crop_name = "MAY_THAT_crop_thanh.png"
    gt_all = json.loads((data / "MAY_THAT_gt.json").read_text())
    gt = gt_all[full_name]
    run = FW / "runs" / "v6_machine_real"
    run.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, image_gt in ((full_name, gt), (crop_name, transformed_crop_gt(gt))):
        image = cv2.imread(str(data / name), cv2.IMREAD_COLOR)
        if image is None:
            raise SystemExit(f"cannot read {name}")
        raw = run / (name + ".bgra")
        cv2.cvtColor(image, cv2.COLOR_BGR2BGRA).tofile(raw)
        entries.append((name, raw, image.shape[1], image.shape[0], image_gt))
    list_path = run / "list.txt"
    list_path.write_text("".join(f"{raw} {w} {h}\n" for _n, raw, w, h, _gt in entries))
    lock0 = hash_lock.verify()
    import subprocess
    proc = subprocess.run([str(binary), "vis", str(list_path)],
                          capture_output=True, text=True, timeout=300)
    lines = proc.stdout.splitlines()
    by_name = {line.split()[0]: line for line in lines if line.split()}
    results = []
    for name, _raw, _w, _h, image_gt in entries:
        line = by_name.get(Path(_raw).name, "MISSING")
        # The harness uses the raw basename, while the report uses the PNG name.
        line = by_name.get(_raw.name, line)
        result = parse_native(line)
        ok, detail = real_eval._check(result, image_gt)
        results.append({"image": name, "ground_truth": image_gt,
                        "native": line, "result": result,
                        "ok": bool(ok), "detail": detail})
    report = {
        "scope": "additional one-frame real-machine vision acceptance; not real-play or ceiling evidence",
        "binary": str(binary), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "returncode": proc.returncode, "stderr": proc.stderr,
        "results": results, "ok": sum(x["ok"] for x in results), "total": len(results),
        "bench_lock_before": lock0, "bench_lock_after": hash_lock.verify(),
        "bench_unchanged": lock0 == hash_lock.verify(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    args.out.with_suffix(".log").write_text(proc.stdout + proc.stderr)
    print(json.dumps({"ok": report["ok"], "total": report["total"],
                      "results": [{"image": x["image"], "ok": x["ok"], "detail": x["detail"]}
                                  for x in results],
                      "bench_unchanged": report["bench_unchanged"]}, ensure_ascii=False), flush=True)
    return 0 if proc.returncode == 0 and report["bench_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
