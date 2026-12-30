#!/usr/bin/env python3
"""Sub-pixel precision test (optical-metrology style "translation scan"):
each real meter image is shifted along the bar axis by fractions of a pixel (bilinear resampling);
a sub-pixel needle estimator must follow the shift linearly (slope ~ 1 px/px) with small residuals.
Reports slope + residual RMS in px for the native (C) vision and the Python baseline vision.
usage: subpixel_test.py [/path/to/fftest]"""
import sys, os, json, subprocess, re, numpy as np, cv2, time
BIN = sys.argv[1] if len(sys.argv) > 1 else '/home/user/.cache/fftest3'
ROOT = '/home/user/fishbot'; OUT = '/home/user/.cache/raw_sub'; os.makedirs(OUT, exist_ok=True)
gt = json.load(open(ROOT + '/bench/data/real_gt.json'))
shifts = [0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0, 1.25, 1.5]
lines = []; meta = {}
for name in sorted(gt):
    img = cv2.imread(ROOT + '/bench/data/real/' + name, cv2.IMREAD_COLOR)
    if img is None: continue
    for d in shifts:
        M = np.float32([[1, 0, 0], [0, 1, d]])                     # shift DOWN by d px along the (vertical) bar axis
        sh = cv2.warpAffine(img, M, (img.shape[1], img.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        bgra = cv2.cvtColor(sh, cv2.COLOR_BGR2BGRA)
        fn = '%s/S%05d__%s.raw' % (OUT, int(d * 1000), name)
        bgra.tofile(fn); lines.append('%s %d %d' % (fn, img.shape[1], img.shape[0])); meta[os.path.basename(fn)] = (name, d, sh)
open(OUT + '/list.txt', 'w').write('\n'.join(lines) + '\n')
t0 = time.time(); res = subprocess.run([BIN, 'vis', OUT + '/list.txt'], capture_output=True, text=True).stdout; tc = time.time() - t0
c_px = {}
for ln in res.splitlines():
    fn = ln.split()[0]
    if fn not in meta or 'NOTFOUND' in ln or 'MEASURE_NULL' in ln: continue
    d = dict(re.findall(r'(\w+)=([-\d.,/]+)', ln)); name, dd, _ = meta[fn]
    nd = float(d['needle'])
    if nd < 0: continue
    c_px.setdefault(name, []).append((dd, nd * int(d['L']) + int(d['top'])))
# python baseline
sys.path.insert(0, ROOT)
from bot import vision as V
p_px = {}; tp = 0.0
for fn, (name, dd, sh) in meta.items():
    t1 = time.time(); r = V.detect(sh); tp += time.time() - t1
    if r.get('found') and r.get('needle_y') is not None: p_px.setdefault(name, []).append((dd, float(r['needle_y'])))
def stats(pts):
    pts = sorted(pts)
    if len(pts) < 5: return None
    x = np.array([p[0] for p in pts]); y = np.array([p[1] for p in pts])
    A = np.vstack([x, np.ones_like(x)]).T; (k, b), *_ = np.linalg.lstsq(A, y, rcond=None)
    resid = y - (k * x + b)
    y_int = np.round(y)                                            # what an integer (whole-pixel) estimator would give
    (ki, bi), *_ = np.linalg.lstsq(A, y_int, rcond=None); resid_i = y_int - (ki * x + bi)
    return k, float(np.sqrt(np.mean(resid ** 2))), float(np.sqrt(np.mean(resid_i ** 2))), len(pts)
print('%-28s %8s %10s %10s   %8s %10s' % ('image', 'C slope', 'C rms px', 'int rms', 'Py slope', 'Py rms px'))
cs = []; ps_ = []
for name in sorted(gt):
    sc = stats(c_px.get(name, [])); sp = stats(p_px.get(name, []))
    if sc: cs.append(sc[1])
    if sp: ps_.append(sp[1])
    print('%-28s %8s %10s %10s   %8s %10s' % (name[:28], '%.3f' % sc[0] if sc else '-', '%.3f' % sc[1] if sc else '-', '%.3f' % sc[2] if sc else '-',
                                              '%.3f' % sp[0] if sp else '-', '%.3f' % sp[1] if sp else '-'))
print('MEDIAN residual rms: C %.3f px (%d images)  |  Python %.3f px (%d images)  |  whole-pixel estimator ~0.29 px' % (
      float(np.median(cs)) if cs else -1, len(cs), float(np.median(ps_)) if ps_ else -1, len(ps_)))
print('time per image: C %.2f ms (find+measure, %d images)  |  Python %.1f ms' % (1000 * tc / len(lines), len(lines), 1000 * tp / len(lines)))
