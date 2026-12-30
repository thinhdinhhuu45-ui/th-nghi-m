"""Gate 1 (real images + negatives) and Gate 2 (random distortions) evaluation.
The detector under test receives ONLY a numpy BGR image (decoded from bytes, random file names,
shuffled order).  It must return a dict:
   found (bool), bar_x0, bar_x1, bar_y0, bar_y1 (float px, interior of the coloured bar),
   needle_y (float px, centre of the black indicator), zone_top, zone_bot (float px, green zone edges)
   needle_pos, zone_lo, zone_hi (normalised 0..1 along the bar interior)
Pass criteria (relative to bar length L in px):
   needle  : |d_pos| <= max(1.5px, 0.6% L)/L
   zone    : |d_pos| <= max(2.5px, 1.2% L)/L   (edge flagged 'occluded' : max(5px, 2.5% L)/L)
   bar y   : |d| <= max(3px, 1.2% L) for top and bottom
   bar x   : centre error <= 0.3*width, width error <= 35%
Negatives : found must be False.
"""
import cv2, numpy as np, json, os, random, tempfile, shutil, time
from . import augment

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_DIR = os.path.join(HERE, 'data', 'real')
NEG_DIR = os.path.join(HERE, 'data', 'negatives')
GT_PATH = os.path.join(HERE, 'data', 'real_gt.json')

def _check(res, gt):
    """Return (ok, details dict) comparing a detection with ground truth (pixel space)."""
    L = float(gt['bar_len_px'])
    det = {}
    if not res or not res.get('found'):
        return False, {'fail': 'not_found'}
    tol_n = max(1.5, 0.006*L)/L
    tol_z_ok = max(2.5, 0.012*L)/L
    tol_z_occ = max(5.0, 0.025*L)/L
    tol_by = max(3.0, 0.012*L)
    by0, by1 = gt['bar_y']
    e_top = abs(res['bar_y0'] - by0); e_bot = abs(res['bar_y1'] - by1)
    bx0, bx1 = gt['bar_x']; wgt = bx1 - bx0 + 1
    e_xc = abs((res['bar_x0']+res['bar_x1'])/2 - (bx0+bx1)/2); e_w = abs((res['bar_x1']-res['bar_x0']+1) - wgt)/wgt
    # normalised positions computed from the detector's own output in pixel space, against GT normalised
    e_needle = abs(res['needle_pos'] - gt['needle_pos'])
    flags = gt.get('zone_flags', ['ok', 'ok'])
    e_zlo = abs(res['zone_lo'] - gt['zone_pos'][0]); e_zhi = abs(res['zone_hi'] - gt['zone_pos'][1])
    tol_lo = tol_z_ok if flags[0] == 'ok' else tol_z_occ
    tol_hi = tol_z_ok if flags[1] == 'ok' else tol_z_occ
    det = dict(e_needle_px=round(e_needle*L, 2), e_zlo_px=round(e_zlo*L, 2), e_zhi_px=round(e_zhi*L, 2),
               e_top=round(e_top, 2), e_bot=round(e_bot, 2), e_xc=round(e_xc, 2), e_w=round(e_w, 3),
               tol_needle_px=round(tol_n*L, 2), tol_zone_px=round(tol_z_ok*L, 2))
    ok = (e_needle <= tol_n and e_zlo <= tol_lo and e_zhi <= tol_hi and e_top <= tol_by and e_bot <= tol_by
          and e_xc <= 0.3*wgt and e_w <= 0.35)
    if not ok:
        fails = []
        if e_needle > tol_n: fails.append('needle')
        if e_zlo > tol_lo: fails.append('zone_lo')
        if e_zhi > tol_hi: fails.append('zone_hi')
        if e_top > tol_by or e_bot > tol_by: fails.append('bar_y')
        if e_xc > 0.3*wgt or e_w > 0.35: fails.append('bar_x')
        det['fail'] = '+'.join(fails)
    return ok, det

def _load_bytes(path):
    with open(path, 'rb') as f:
        b = np.frombuffer(f.read(), np.uint8)
    return cv2.imdecode(b, cv2.IMREAD_COLOR)

def evaluate_real(detector, verbose=True):
    """Gate 1: all real images must be read correctly, all negatives must be rejected."""
    rng = random.SystemRandom()
    gts = json.load(open(GT_PATH))
    tmp = tempfile.mkdtemp(prefix='g1_')
    hidden = {}
    for name in gts:
        fn = '%032x.png' % rng.getrandbits(128)
        img = _load_bytes(os.path.join(REAL_DIR, name))
        cv2.imwrite(os.path.join(tmp, fn), img)       # re-encode lossless, random name, no size hint
        hidden[fn] = name
    files = sorted(os.listdir(tmp)); rng.shuffle(files)
    results = []; n_ok = 0; t_sum = 0.0
    for fn in files:
        img = _load_bytes(os.path.join(tmp, fn))
        t0 = time.perf_counter(); res = detector(img); t_sum += time.perf_counter()-t0
        ok, det = _check(res, gts[hidden[fn]])
        n_ok += ok; results.append(dict(src=hidden[fn], ok=bool(ok), **det))
        if verbose: print('  [G1] %-26s %s %s' % (hidden[fn], 'PASS' if ok else 'FAIL', det))
    shutil.rmtree(tmp, ignore_errors=True)
    # negatives
    negs = sorted(os.listdir(NEG_DIR)); rng.shuffle(negs)
    fp = []
    for fn in negs:
        img = _load_bytes(os.path.join(NEG_DIR, fn))
        if img is None: continue
        res = detector(img)
        if res and res.get('found'):
            fp.append(fn)
    if verbose:
        print('  [G1] real images: %d/%d  negatives false-positives: %d/%d  mean detector time %.1f ms' % (n_ok, len(files), len(fp), len(negs), 1000*t_sum/max(1, len(files))))
        for f in fp: print('     FP:', f)
    return dict(n_ok=n_ok, n_total=len(files), fp=fp, n_neg=len(negs), results=results, ms_per_image=1000*t_sum/max(1, len(files)))

def evaluate_robust(detector, per_image=12, verbose=True, log_path=None):
    """Gate 2: fresh SystemRandom distortion set, random names; returns pass rate and per-image log."""
    rng = random.SystemRandom()
    tmp = tempfile.mkdtemp(prefix='g2_')
    hidden = augment.make_set(REAL_DIR, GT_PATH, tmp, per_image=per_image, rng=rng)
    files = sorted(hidden.keys()); rng.shuffle(files)
    n_ok = 0; logs = []
    for fn in files:
        img = _load_bytes(os.path.join(tmp, fn))
        res = detector(img)
        ok, det = _check(res, hidden[fn]['gt'])
        n_ok += ok
        logs.append(dict(file=fn, src=hidden[fn]['src'], ok=bool(ok), desc=hidden[fn]['desc'], **det))
        if verbose and not ok:
            print('  [G2] FAIL %-26s %s %s' % (hidden[fn]['src'], det, hidden[fn]['desc']))
    if log_path:
        with open(log_path, 'w') as f:
            for l in logs: f.write(json.dumps(l) + '\n')
    rate = n_ok/len(files)
    if verbose: print('  [G2] distorted images: %d/%d = %.2f%%' % (n_ok, len(files), 100*rate))
    # keep failing images for inspection
    keep = os.path.join(HERE, '..', 'runs', 'g2_fail'); os.makedirs(keep, exist_ok=True)
    for l in logs:
        if not l['ok']:
            shutil.copy(os.path.join(tmp, l['file']), os.path.join(keep, l['src'].split('.')[0] + '_' + l['file'][:8] + '.png'))
    shutil.rmtree(tmp, ignore_errors=True)
    return dict(n_ok=n_ok, n_total=len(files), rate=rate, logs=logs)
