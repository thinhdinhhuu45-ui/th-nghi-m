"""Seeded dev robustness set (reproducible): python3 tools/dev/g2dev.py SEED PER [-v]"""
import sys, os, json, random, time, collections
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT)
import cv2, numpy as np
from bench import augment, real_eval
from bot import vision
seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1; per = int(sys.argv[2]) if len(sys.argv) > 2 else 30
gt = json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json')))
rng = random.Random(seed)
rows = []; t = time.time()
for name, g in gt.items():
    img = cv2.imread(os.path.join(ROOT, 'bench/data/real', name), cv2.IMREAD_COLOR)
    for i in range(per):
        im2, g2, desc = augment.distort(img, g, rng)
        res = vision.detect(im2)
        ok, det = real_eval._check(res, g2)
        rows.append(dict(src=name, i=i, ok=ok, desc=desc, **det))
n = len(rows); nok = sum(r['ok'] for r in rows)
print('seed', seed, 'pass %d/%d = %.1f%%  (%.1fs)' % (nok, n, 100*nok/n, time.time()-t))
by = collections.defaultdict(lambda: [0, 0])
for r in rows: by[r['src']][0] += r['ok']; by[r['src']][1] += 1
print({k: '%d/%d' % tuple(v) for k, v in by.items()})
fc = collections.Counter(r.get('fail', '?') for r in rows if not r['ok'])
print('fail types', dict(fc))
def clip_free(d):
    # no information-destroying clipping: the three channels of the zone-edge colour (R130,G249,B10) stay inside (3,252)
    cg = d.get('chan_gain', [1, 1, 1])
    f = lambda x: (((x/255.0)**d['gamma']*255 - 128)*d['contrast'] + 128)*d['gain'] + d['offset']
    return all(3 < v < 252 for v in (cg[2]*f(130), cg[1]*f(249), cg[0]*f(10)))
cf = [r for r in rows if clip_free(r['desc'])]
print('clip-free subset: %d/%d = %.1f%%   (clipped subset: %d/%d = %.1f%%)' % (sum(r['ok'] for r in cf), len(cf), 100*sum(r['ok'] for r in cf)/max(1, len(cf)),
      sum(r['ok'] for r in rows if r not in cf), n-len(cf), 100*sum(r['ok'] for r in rows if r not in cf)/max(1, n-len(cf))))
json.dump(rows, open(os.path.join(ROOT, 'runs/dev/g2dev_rows_seed%d.json' % seed), 'w'))
if '-v' in sys.argv:
    for r in rows:
        if not r['ok']:
            d = r['desc']; print(r['src'][:12], r['i'], r.get('fail'), {k: v for k, v in d.items() if k in ('scale', 'gain', 'offset', 'gamma', 'contrast', 'chan_gain', 'hue_shift', 'blur_sigma', 'noise_sigma', 'jpeg_q')},
                                 'eN %.1f zlo %.1f zhi %.1f top %.1f bot %.1f tolz %.1f' % (r.get('e_needle_px', -1), r.get('e_zlo_px', -1), r.get('e_zhi_px', -1), r.get('e_top', -1), r.get('e_bot', -1), r.get('tol_zone_px', -1)))
