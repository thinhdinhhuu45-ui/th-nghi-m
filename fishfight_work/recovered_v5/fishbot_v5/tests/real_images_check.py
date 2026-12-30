#!/usr/bin/env python3
"""Real-image gate for the native vision: 8 real meter images x {ORIG, TRAN(sposed), DIM45, DIM30, WHITE(needle)} against
bench/data/real_gt.json, plus 77 negatives x {NEG, NEGT, NEGD} that must all be NOTFOUND (fail-closed).
Tolerances: needle max(1.5 px, 0.6 % L); zone edge max(2.5 px, 1.2 % L) (edges hidden under the needle are skipped);
bar extent 1.5 % L.  Regenerates the .raw set from the locked bench images if /home/user/.cache/raw2 is missing.
usage: real_images_check.py [/path/to/fftest]"""
import sys, os, json, re, subprocess, collections, numpy as np, cv2
BIN = sys.argv[1] if len(sys.argv) > 1 else '/home/user/.cache/fftest3'
ROOT = '/home/user/fishbot'; RAW = '/home/user/.cache/raw2'
gt = json.load(open(ROOT + '/bench/data/real_gt.json'))
if not os.path.exists(RAW + '/list.txt'):
    os.makedirs(RAW, exist_ok=True); lines = []
    def put(tag, name, img):
        fn = '%s/%s__%s.raw' % (RAW, tag, name); cv2.cvtColor(img, cv2.COLOR_BGR2BGRA).tofile(fn)
        lines.append('%s %d %d' % (fn, img.shape[1], img.shape[0]))
    for name in sorted(gt):
        im = cv2.imread(ROOT + '/bench/data/real/' + name, cv2.IMREAD_COLOR)
        put('ORIG', name, im); put('TRAN', name, np.ascontiguousarray(im.transpose(1, 0, 2)))
        put('DIM45', name, (im * 0.45).astype(np.uint8)); put('DIM30', name, (im * 0.30).astype(np.uint8))
        g = gt[name]; w = im.copy(); y0, y1 = g['needle_band']; x0, x1 = g['bar_x']
        w[y0:y1 + 1, x0:x1 + 1] = 245; put('WHITE', name, w)
    for name in sorted(os.listdir(ROOT + '/bench/data/negatives')):
        im = cv2.imread(ROOT + '/bench/data/negatives/' + name, cv2.IMREAD_COLOR)
        if im is None: continue
        put('NEG', name, im); put('NEGT', name, np.ascontiguousarray(im.transpose(1, 0, 2))); put('NEGD', name, (im * 0.45).astype(np.uint8))
    open(RAW + '/list.txt', 'w').write('\n'.join(lines) + '\n')
out = subprocess.run([BIN, 'vis', RAW + '/list.txt'], capture_output=True, text=True).stdout
res = collections.defaultdict(list); fp = collections.Counter(); negn = collections.Counter(); tm = collections.defaultdict(list)
for line in out.splitlines():
    name = line.split()[0]; kind, f = name.split('__', 1); f = f[:-4]
    if kind.startswith('NEG'):
        negn[kind] += 1
        if 'NOTFOUND' not in line: fp[kind] += 1; print('  FALSE POSITIVE:', line.strip()[:120])
        continue
    if 'NOTFOUND' in line or 'MEASURE_NULL' in line: res[kind].append((f, 'NOTFOUND')); continue
    d = dict(re.findall(r'(\w+)=([-\d.,/]+)', line)); g = gt[f]; L = g['bar_len_px']
    top = int(d['top']); Lm = int(d['L']); needle = float(d['needle']); zlo = float(d['zlo']); zhi = float(d['zhi'])
    tm[kind].append((float(d['find_ms']), float(d['meas_ms'])))
    tolN = max(1.5, 0.006 * L); tolZ = max(2.5, 0.012 * L)
    eN = abs(needle * Lm + top - g['needle_y'])
    ez0 = abs(zlo * Lm + top - g['zone'][0]) if zlo >= 0 else None
    ez1 = abs(zhi * Lm + top - (g['zone'][1] + 1)) if zhi >= 0 else None
    nb = g['needle_band']; pad = 0.03 * L
    hid0 = zlo < 0 and needle >= 0 and nb[0] - pad <= g['zone'][0] <= nb[1] + pad
    hid1 = zhi < 0 and needle >= 0 and nb[0] - pad <= g['zone'][1] + 1 <= nb[1] + pad
    eT = abs(top - g['bar_y'][0]); eB = abs(top + Lm - g['bar_y'][1]); ext_ok = eT <= max(2, 0.015 * L) and eB <= max(2, 0.015 * L)
    good = ext_ok and needle >= 0 and eN <= tolN and (hid0 or (ez0 is not None and ez0 <= tolZ)) and (hid1 or (ez1 is not None and ez1 <= tolZ))
    res[kind].append((f, 'OK' if good else 'BAD eN=%.2f/%.1f ez=%s/%s' % (eN, tolN, '%.1f' % ez0 if ez0 is not None else '-', '%.1f' % ez1 if ez1 is not None else '-'), eN))
allok = True
for kind in ['ORIG', 'TRAN', 'DIM45', 'DIM30', 'WHITE']:
    ok = sum(1 for r in res[kind] if r[1] == 'OK'); t = tm[kind]; errs = [r[2] for r in res[kind] if len(r) > 2]
    print('%-6s %d/%d OK   needle |err| median %.2f px   find %.1f ms  measure %.2f ms (max %.2f)' % (
          kind, ok, len(res[kind]), float(np.median(errs)) if errs else -1, sum(a for a, b in t) / max(1, len(t)), sum(b for a, b in t) / max(1, len(t)), max([b for a, b in t] or [0])))
    for r in res[kind]:
        if r[1] != 'OK': print('      ', r[0], r[1])
    if kind != 'WHITE' and ok != len(res[kind]): allok = False
negline = ', '.join('%s %d/%d FP' % (k, fp[k], negn[k]) for k in sorted(negn)); print('negatives: ' + negline)
if sum(fp.values()) > 0: allok = False
print('REAL_IMAGES_GATE', 'PASS' if allok else 'FAIL')
sys.exit(0 if allok else 1)
